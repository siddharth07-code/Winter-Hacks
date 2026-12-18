from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import anyio
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from .api_models import ApiSettings, Artifact, JobStatus, LoopCapacityLimiter

_HEADER_BYTES = 8192
_MAX_REPORT_BYTES = 64 * 1024 * 1024
_SOURCE_CHUNK_BYTES = 64 * 1024
_ATTEMPT_TOKEN_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
logger = logging.getLogger(__name__)


class ArtifactStorageError(Exception):
    """A storage operation failed without a safe provider diagnostic."""


class SourceIntegrityError(ArtifactStorageError):
    """The staged source archive failed integrity or size verification."""


@dataclass(frozen=True, slots=True)
class StoredScan:
    status: JobStatus
    lengths: dict[Artifact, int]
    etag: str
    key: str = ""


def _tenant_hash(owner: str) -> str:
    # Hash the verified subject so even an unusual claim cannot alter the prefix.
    return hashlib.sha256(owner.encode()).hexdigest()


def object_key(owner: str, job_id: UUID) -> str:
    return f"users/{_tenant_hash(owner)}/scans/{job_id}/reports.bin"


def attempt_object_key(owner: str, job_id: UUID, attempt_token: str) -> str:
    if not _ATTEMPT_TOKEN_RE.fullmatch(attempt_token):
        raise ValueError("Invalid scan attempt token")
    return f"users/{_tenant_hash(owner)}/scans/{job_id}/attempts/{attempt_token}/reports.bin"


def validate_report_key(owner: str, job_id: UUID, key: str) -> str:
    legacy = object_key(owner, job_id)
    if key == legacy:
        return key
    prefix = f"users/{_tenant_hash(owner)}/scans/{job_id}/attempts/"
    suffix = "/reports.bin"
    if key.startswith(prefix) and key.endswith(suffix):
        token = key[len(prefix) : -len(suffix)]
        if _ATTEMPT_TOKEN_RE.fullmatch(token):
            return key
    raise ArtifactStorageError("Invalid report object key for scan owner")


def source_object_key(owner: str, job_id: UUID) -> str:
    return f"staging/users/{_tenant_hash(owner)}/scans/{job_id}/source.zip"


class S3Artifacts:
    def __init__(self, settings: ApiSettings, *, client=None) -> None:
        if not settings.s3_bucket:
            raise ValueError("S3 storage requires a configured bucket")
        self.bucket = settings.s3_bucket
        self.max_upload_bytes = settings.max_upload_bytes
        self.client = (
            client
            if client is not None
            else boto3.client(
                "s3",
                region_name=settings.s3_region,
                config=Config(
                    connect_timeout=settings.s3_connect_timeout,
                    read_timeout=settings.s3_read_timeout,
                    retries={"mode": "standard", "total_max_attempts": settings.s3_attempts},
                ),
            )
        )
        self._capacity = LoopCapacityLimiter(settings.workers + 4)

    async def _run(self, function, *args):
        try:
            return await anyio.to_thread.run_sync(
                function, *args, limiter=self._capacity.current()
            )
        except ArtifactStorageError:
            raise
        except Exception:
            raise ArtifactStorageError("S3 operation failed") from None

    async def put(
        self,
        owner: str,
        status: JobStatus,
        reports: dict[Artifact, bytes],
        *,
        key: str | None = None,
    ) -> str:
        target_key = (
            validate_report_key(owner, status.id, key)
            if key is not None
            else object_key(owner, status.id)
        )

        def upload() -> str:
            header = json.dumps(
                {
                    "format": 1,
                    "status": status.model_dump(mode="json"),
                    "lengths": {
                        artifact: len(reports[artifact]) for artifact in status.available_results
                    },
                }
            ).encode()
            if len(header) > _HEADER_BYTES:
                raise ArtifactStorageError("Artifact header exceeded its budget")
            body = b"".join(
                [
                    header.ljust(_HEADER_BYTES),
                    *(reports[artifact] for artifact in status.available_results),
                ]
            )
            self.client.put_object(
                Bucket=self.bucket,
                Key=target_key,
                Body=body,
                ContentType="application/octet-stream",
                ServerSideEncryption="AES256",
                CacheControl="no-store",
            )
            return target_key

        return await self._run(upload)

    def _exact_key_present(self, key: str) -> bool:
        page = self.client.list_objects_v2(Bucket=self.bucket, Prefix=key, MaxKeys=1)
        for item in page.get("Contents", []):
            if isinstance(item, dict):
                if item.get("Key") == key:
                    return True
            elif item == key:
                return True
        return False

    def _is_missing_error(self, key: str, exc: ClientError) -> bool:
        code = exc.response["Error"]["Code"]
        if code in {"NoSuchKey", "404", "NotFound"}:
            return True
        if code in {"AccessDenied", "403"}:
            # S3 can mask an absent object as 403. Check only this exact key prefix.
            return not self._exact_key_present(key)
        return False

    def _range(self, key: str, start: int, size: int, etag: str | None = None):
        conditions = {"IfMatch": etag} if etag else {}
        try:
            response = self.client.get_object(
                Bucket=self.bucket,
                Key=key,
                Range=f"bytes={start}-{start + size - 1}",
                **conditions,
            )
        except ClientError as exc:
            if self._is_missing_error(key, exc):
                return None
            raise
        stream = response["Body"]
        try:
            data = stream.read(size + 1)
        finally:
            stream.close()
        if len(data) != size:
            raise ArtifactStorageError("Incomplete artifact")
        return data, response["ETag"]

    async def put_source(self, owner: str, job_id: UUID, path: Path) -> tuple[str, str]:
        def upload() -> tuple[str, str]:
            hasher = hashlib.sha256()
            with path.open("rb") as handle:
                while chunk := handle.read(_SOURCE_CHUNK_BYTES):
                    hasher.update(chunk)
            digest = hasher.hexdigest()
            key = source_object_key(owner, job_id)
            extra = {
                "ContentType": "application/zip",
                "ServerSideEncryption": "AES256",
                "CacheControl": "no-store",
                "Metadata": {"scan-id": str(job_id), "archive-sha256": digest},
            }
            if hasattr(self.client, "upload_fileobj"):
                with path.open("rb") as handle:
                    self.client.upload_fileobj(handle, self.bucket, key, ExtraArgs=extra)
            else:
                self.client.put_object(Bucket=self.bucket, Key=key, Body=path.read_bytes(), **extra)
            return key, digest

        return await self._run(upload)

    async def download_source(
        self,
        owner: str,
        job_id: UUID,
        destination: Path,
        *,
        expected_sha256: str | None = None,
    ) -> bool:
        def download() -> bool:
            key = source_object_key(owner, job_id)
            try:
                response = self.client.get_object(Bucket=self.bucket, Key=key)
            except ClientError as exc:
                if self._is_missing_error(key, exc):
                    return False
                raise
            stream = response["Body"]
            hasher = hashlib.sha256()
            total = 0
            try:
                with destination.open("wb") as output:
                    while chunk := stream.read(_SOURCE_CHUNK_BYTES):
                        total += len(chunk)
                        if total > self.max_upload_bytes:
                            raise SourceIntegrityError("Staged archive exceeded upload limit")
                        hasher.update(chunk)
                        output.write(chunk)
            finally:
                stream.close()
            if total == 0:
                raise SourceIntegrityError("Staged archive is empty")
            if expected_sha256 is not None and hasher.hexdigest() != expected_sha256:
                raise SourceIntegrityError("Staged archive checksum mismatch")
            return True

        return await self._run(download)

    async def source_exists(self, owner: str, job_id: UUID) -> bool:
        def check() -> bool:
            return self._exact_key_present(source_object_key(owner, job_id))

        return await self._run(check)

    async def delete_source(self, owner: str, job_id: UUID) -> bool:
        def remove() -> bool:
            key = source_object_key(owner, job_id)
            if not hasattr(self.client, "list_object_versions"):
                self.client.delete_object(Bucket=self.bucket, Key=key)
                return True

            key_marker: str | None = None
            version_marker: str | None = None
            try:
                for _ in range(25):
                    params: dict[str, object] = {
                        "Bucket": self.bucket,
                        "Prefix": key,
                        "MaxKeys": 100,
                    }
                    if key_marker is not None:
                        params["KeyMarker"] = key_marker
                    if version_marker is not None:
                        params["VersionIdMarker"] = version_marker
                    page = self.client.list_object_versions(**params)
                    entries = [
                        *page.get("Versions", []),
                        *page.get("DeleteMarkers", []),
                    ]
                    for entry in entries:
                        if entry.get("Key") != key:
                            continue
                        version_id = entry.get("VersionId")
                        delete_kwargs: dict[str, object] = {"Bucket": self.bucket, "Key": key}
                        if version_id:
                            delete_kwargs["VersionId"] = version_id
                        try:
                            self.client.delete_object(**delete_kwargs)
                        except ClientError as exc:
                            code = exc.response["Error"]["Code"]
                            if code in {"NoSuchVersion", "NoSuchKey", "404", "NotFound"}:
                                continue
                            raise
                    if not page.get("IsTruncated"):
                        return True
                    key_marker = page.get("NextKeyMarker")
                    version_marker = page.get("NextVersionIdMarker")
                return False
            except ClientError as exc:
                code = exc.response["Error"]["Code"]
                if code in {"AccessDenied", "403", "NotImplemented"}:
                    logger.warning(
                        "Falling back to unversioned source cleanup for scan %s (%s)",
                        job_id,
                        code,
                    )
                    self.client.delete_object(Bucket=self.bucket, Key=key)
                    return False
                raise

        return await self._run(remove)

    async def get(
        self, owner: str, job_id: UUID, *, key: str | None = None
    ) -> StoredScan | None:
        target_key = (
            validate_report_key(owner, job_id, key)
            if key is not None
            else object_key(owner, job_id)
        )

        def read() -> StoredScan | None:
            result = self._range(target_key, 0, _HEADER_BYTES)
            if result is None:
                return None
            data, etag = result
            header = json.loads(data)
            status = JobStatus.model_validate(header["status"])
            lengths = {Artifact(k): value for k, value in header["lengths"].items()}
            if (
                header["format"] != 1
                or status.id != job_id
                or tuple(lengths) != status.available_results
                or any(type(n) is not int or n <= 0 for n in lengths.values())
                or sum(lengths.values()) > _MAX_REPORT_BYTES
            ):
                raise ArtifactStorageError("Invalid artifact header")
            return StoredScan(status, lengths, etag, target_key)

        return await self._run(read)

    async def report(self, owner: str, stored: StoredScan, artifact: Artifact) -> bytes | None:
        target_key = stored.key or object_key(owner, stored.status.id)
        offset = _HEADER_BYTES
        for kind, size in stored.lengths.items():
            if kind == artifact:
                result = await self._run(self._range, target_key, offset, size, stored.etag)
                return result[0] if result else None
            offset += size
        return None

    async def delete(self, owner: str, job_id: UUID) -> None:
        def remove() -> None:
            self.client.delete_object(Bucket=self.bucket, Key=object_key(owner, job_id))

        await self._run(remove)

    async def delete_key(self, owner: str, job_id: UUID, key: str) -> None:
        target_key = validate_report_key(owner, job_id, key)

        def remove() -> None:
            self.client.delete_object(Bucket=self.bucket, Key=target_key)

        await self._run(remove)

    async def copy_key(self, owner: str, job_id: UUID, src_key: str, dst_key: str) -> str:
        src = validate_report_key(owner, job_id, src_key)
        dst = validate_report_key(owner, job_id, dst_key)

        def copy() -> str:
            if hasattr(self.client, "copy_object"):
                self.client.copy_object(
                    Bucket=self.bucket,
                    Key=dst,
                    CopySource={"Bucket": self.bucket, "Key": src},
                    ServerSideEncryption="AES256",
                    MetadataDirective="COPY",
                )
            else:
                response = self.client.get_object(Bucket=self.bucket, Key=src)
                stream = response["Body"]
                try:
                    data = stream.read()
                finally:
                    stream.close()
                self.client.put_object(
                    Bucket=self.bucket,
                    Key=dst,
                    Body=data,
                    ContentType="application/octet-stream",
                    ServerSideEncryption="AES256",
                    CacheControl="no-store",
                )
            return dst

        return await self._run(copy)

    async def delete_scan_attempts(self, owner: str, job_id: UUID) -> None:
        prefix = f"users/{_tenant_hash(owner)}/scans/{job_id}/attempts/"

        def remove() -> None:
            token: str | None = None
            try:
                for _ in range(10):
                    params: dict[str, object] = {
                        "Bucket": self.bucket,
                        "Prefix": prefix,
                        "MaxKeys": 100,
                    }
                    if token is not None:
                        params["ContinuationToken"] = token
                    page = self.client.list_objects_v2(**params)
                    for item in page.get("Contents", []):
                        item_key = item.get("Key") if isinstance(item, dict) else item
                        if isinstance(item_key, str) and item_key.startswith(prefix):
                            self.client.delete_object(Bucket=self.bucket, Key=item_key)
                    if not page.get("IsTruncated"):
                        return
                    token = page.get("NextContinuationToken")
            except ClientError as exc:
                if exc.response["Error"]["Code"] in {"AccessDenied", "403"}:
                    return
                raise

        await self._run(remove)
