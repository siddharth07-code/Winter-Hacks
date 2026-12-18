from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

import anyio
import boto3
from boto3.dynamodb.types import TypeSerializer
from botocore.config import Config
from botocore.exceptions import ClientError

from . import __version__
from .api_artifacts import ArtifactStorageError, object_key, validate_report_key
from .api_models import (
    TERMINAL_STATES,
    ApiSettings,
    JobState,
    JobStatus,
    LoopCapacityLimiter,
    ScanHistory,
)


class ScanRepositoryError(Exception):
    """Metadata could not be read or written safely."""


class ScanStateConflict(ScanRepositoryError):
    """The requested write does not match the persisted lifecycle state."""


class IdempotencyConflictError(ScanRepositoryError):
    """An idempotency key was reused for a different payload."""


@dataclass(frozen=True, slots=True)
class PersistedScanRecord:
    owner: str
    status: JobStatus
    source_key: str | None = None
    report_key: str | None = None
    archive_sha256: str | None = None
    lease_token: str | None = None
    lease_expires_at: int | None = None
    worker_id: str | None = None
    attempt_count: int = 0
    enqueued_at: int | None = None
    updated_at: int | None = None
    deleting: bool = False
    expires_at: int | None = None


@dataclass(frozen=True, slots=True)
class ClaimOutcome:
    kind: Literal["claimed", "busy", "terminal", "missing"]
    record: PersistedScanRecord | None = None
    previous_lease_token: str | None = None


def _key(owner: str, scan_id: UUID) -> dict:
    return {"user_id": {"S": owner}, "scan_id": {"S": str(scan_id)}}


def _idempotency_key(owner: str, idempotency_key: str) -> dict:
    digest = hashlib.sha256(idempotency_key.encode()).hexdigest()
    return {"user_id": {"S": f"idempotency#{owner}"}, "scan_id": {"S": digest}}


def _visible(item: dict, now: int) -> bool:
    return not item.get("deleting") and (
        "expires_at" not in item or int(item["expires_at"]["N"]) > now
    )


def _int_attr(item: dict, name: str) -> int | None:
    attr = item.get(name)
    return int(attr["N"]) if attr and "N" in attr else None


def _str_attr(item: dict, name: str) -> str | None:
    attr = item.get(name)
    return attr["S"] if attr and "S" in attr else None


def _parse_record(owner: str, scan_id: UUID, item: dict) -> PersistedScanRecord:
    if _str_attr(item, "user_id") != owner or _str_attr(item, "scan_id") != str(scan_id):
        raise ScanRepositoryError("Persisted scan ownership mismatch")
    raw_report_key = _str_attr(item, "report_key")
    if raw_report_key is not None:
        try:
            raw_report_key = validate_report_key(owner, scan_id, raw_report_key)
        except ArtifactStorageError as exc:
            raise ScanRepositoryError("Persisted report key mismatch") from exc
    return PersistedScanRecord(
        owner=owner,
        status=JobStatus.model_validate_json(item["status"]["S"]),
        source_key=_str_attr(item, "source_key"),
        report_key=raw_report_key,
        archive_sha256=_str_attr(item, "archive_sha256"),
        lease_token=_str_attr(item, "lease_token"),
        lease_expires_at=_int_attr(item, "lease_expires_at"),
        worker_id=_str_attr(item, "worker_id"),
        attempt_count=_int_attr(item, "attempt_count") or 0,
        enqueued_at=_int_attr(item, "enqueued_at"),
        updated_at=_int_attr(item, "updated_at"),
        deleting=bool(item.get("deleting", {}).get("BOOL")),
        expires_at=_int_attr(item, "expires_at"),
    )


class DynamoScanRepository:
    def __init__(self, settings: ApiSettings, *, client=None) -> None:
        self.settings = settings
        self.client = (
            client
            if client is not None
            else boto3.client(
                "dynamodb",
                region_name=settings.dynamodb_region,
                config=Config(
                    connect_timeout=settings.dynamodb_connect_timeout,
                    read_timeout=settings.dynamodb_read_timeout,
                    retries={
                        "mode": "standard",
                        "total_max_attempts": settings.dynamodb_attempts,
                    },
                ),
            )
        )
        self._capacity = LoopCapacityLimiter(settings.workers + 4)

    async def _call(self, method: str, **params) -> dict:
        def invoke():
            return getattr(self.client, method)(TableName=self.settings.dynamodb_table, **params)

        try:
            return await anyio.to_thread.run_sync(invoke, limiter=self._capacity.current())
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ScanStateConflict("Scan state changed") from None
        except Exception:
            pass
        raise ScanRepositoryError("DynamoDB operation failed")

    async def get(
        self, owner: str, scan_id: UUID, *, for_deletion: bool = False
    ) -> JobStatus | None:
        row = await self._call("get_item", Key=_key(owner, scan_id), ConsistentRead=True)
        item = row.get("Item")
        if not item or (
            not for_deletion and not _visible(item, int(datetime.now(UTC).timestamp()))
        ):
            return None
        return JobStatus.model_validate_json(item["status"]["S"])

    async def history(self, owner: str, cursor: UUID | None, limit: int) -> ScanHistory:
        start = {"ExclusiveStartKey": _key(owner, cursor)} if cursor else {}
        result = await self._call(
            "query",
            KeyConditionExpression="user_id = :owner",
            FilterExpression="attribute_not_exists(deleting) AND "
            "(attribute_not_exists(expires_at) OR expires_at > :now)",
            ExpressionAttributeValues={
                ":owner": {"S": owner},
                ":now": {"N": str(int(datetime.now(UTC).timestamp()))},
            },
            ConsistentRead=True,
            Limit=limit,
            ScanIndexForward=False,
            **start,
        )
        items = [JobStatus.model_validate_json(item["status"]["S"]) for item in result["Items"]]
        items.sort(key=lambda status: (status.created_at, status.id), reverse=True)
        last = result.get("LastEvaluatedKey")
        return ScanHistory(
            persistent=True,
            scans=tuple(items),
            next_cursor=UUID(last["scan_id"]["S"]) if last else None,
        )

    async def save(self, owner: str, status: JobStatus) -> None:
        snapshot = status.model_dump_json()
        item = {
            **_key(owner, status.id),
            "state": {"S": status.state.value},
            "status": {"S": snapshot},
            "config": TypeSerializer().serialize(
                {
                    "engine_version": __version__,
                    "ingestion": {
                        name: getattr(self.settings, name)
                        for name in (
                            "max_upload_bytes",
                            "max_expanded_bytes",
                            "max_file_bytes",
                            "max_files",
                            "max_archive_members",
                            "max_compression_ratio",
                            "max_result_bytes",
                        )
                    },
                }
            ),
        }
        values = {":same": {"S": snapshot}}
        condition = "attribute_not_exists(scan_id) OR #status = :same"
        if status.state != JobState.QUEUED:
            previous = "running" if status.state in TERMINAL_STATES else "queued"
            condition = "#state = :previous OR #status = :same"
            values[":previous"] = {"S": previous}
            if status.state == JobState.FAILED:
                # A worker can fail before it successfully records RUNNING.
                condition += " OR #state = :queued"
                values[":queued"] = {"S": JobState.QUEUED.value}
        if status.state in TERMINAL_STATES:
            if status.finished_at is None:
                raise ValueError("Terminal scans require a completion timestamp")
            if status.available_results:
                item["report_key"] = {"S": object_key(owner, status.id)}
            if self.settings.dynamodb_retention_days:
                expiration = status.finished_at + timedelta(
                    days=self.settings.dynamodb_retention_days
                )
                item["expires_at"] = {"N": str(int(expiration.timestamp()))}
        names = {"#status": "status"}
        if status.state != JobState.QUEUED:
            names["#state"] = "state"
        await self._call(
            "put_item",
            Item=item,
            ConditionExpression=f"attribute_not_exists(deleting) AND ({condition})",
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
        )

    async def begin_delete(self, owner: str, scan_id: UUID) -> None:
        await self._call(
            "update_item",
            Key=_key(owner, scan_id),
            UpdateExpression="SET deleting = :true REMOVE expires_at",
            ConditionExpression="#state IN (:completed, :partial, :failed)",
            ExpressionAttributeNames={"#state": "state"},
            ExpressionAttributeValues={
                ":true": {"BOOL": True},
                **{f":{state.value}": {"S": state.value} for state in TERMINAL_STATES},
            },
        )

    async def finish_delete(self, owner: str, scan_id: UUID) -> None:
        await self._call(
            "delete_item",
            Key=_key(owner, scan_id),
            ConditionExpression="attribute_not_exists(scan_id) OR deleting = :true",
            ExpressionAttributeValues={":true": {"BOOL": True}},
        )

    def _config_attr(self) -> dict:
        return TypeSerializer().serialize(
            {
                "engine_version": __version__,
                "ingestion": {
                    name: getattr(self.settings, name)
                    for name in (
                        "max_upload_bytes",
                        "max_expanded_bytes",
                        "max_file_bytes",
                        "max_files",
                        "max_archive_members",
                        "max_compression_ratio",
                        "max_result_bytes",
                    )
                },
            }
        )

    async def reserve_idempotency(
        self,
        owner: str,
        idempotency_key: str,
        scan_id: UUID,
        archive_sha256: str,
        *,
        ttl_seconds: int = 86_400,
    ) -> tuple[bool, UUID]:
        key = _idempotency_key(owner, idempotency_key)
        now_ts = int(datetime.now(UTC).timestamp())
        item = {
            **key,
            "target_scan_id": {"S": str(scan_id)},
            "archive_sha256": {"S": archive_sha256},
            "created_at": {"N": str(now_ts)},
            "expires_at": {"N": str(now_ts + ttl_seconds)},
        }
        for _ in range(2):
            try:
                await self._call(
                    "put_item",
                    Item=item,
                    ConditionExpression="attribute_not_exists(scan_id) OR expires_at <= :now",
                    ExpressionAttributeValues={":now": {"N": str(now_ts)}},
                )
                return True, scan_id
            except ScanStateConflict:
                row = await self._call("get_item", Key=key, ConsistentRead=True)
                existing = row.get("Item")
                if not existing:
                    continue
                if _int_attr(existing, "expires_at") is not None and (
                    int(existing["expires_at"]["N"]) <= now_ts
                ):
                    continue
                if existing.get("archive_sha256", {}).get("S") != archive_sha256:
                    raise IdempotencyConflictError(
                        "Idempotency key was already used for a different archive."
                    ) from None
                return False, UUID(existing["target_scan_id"]["S"])
        raise ScanRepositoryError("Could not reserve idempotency key")

    async def release_idempotency(
        self, owner: str, idempotency_key: str, scan_id: UUID
    ) -> None:
        try:
            await self._call(
                "delete_item",
                Key=_idempotency_key(owner, idempotency_key),
                ConditionExpression="attribute_not_exists(scan_id) OR target_scan_id = :target",
                ExpressionAttributeValues={":target": {"S": str(scan_id)}},
            )
        except ScanStateConflict:
            pass

    async def create_queued_scan(
        self,
        owner: str,
        status: JobStatus,
        *,
        source_key: str,
        archive_sha256: str,
    ) -> None:
        if status.state != JobState.QUEUED:
            raise ValueError("Initial scan status must be queued")
        now_ts = int(datetime.now(UTC).timestamp())
        item = {
            **_key(owner, status.id),
            "state": {"S": status.state.value},
            "status": {"S": status.model_dump_json()},
            "config": self._config_attr(),
            "source_key": {"S": source_key},
            "archive_sha256": {"S": archive_sha256},
            "attempt_count": {"N": "0"},
            "updated_at": {"N": str(now_ts)},
        }
        await self._call(
            "put_item",
            Item=item,
            ConditionExpression="attribute_not_exists(deleting) AND attribute_not_exists(scan_id)",
        )

    async def mark_enqueued(self, owner: str, scan_id: UUID) -> None:
        now_ts = int(datetime.now(UTC).timestamp())
        try:
            await self._call(
                "update_item",
                Key=_key(owner, scan_id),
                UpdateExpression="SET enqueued_at = :now, updated_at = :now",
                ConditionExpression="attribute_not_exists(deleting) AND #state = :queued",
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues={
                    ":now": {"N": str(now_ts)},
                    ":queued": {"S": JobState.QUEUED.value},
                },
            )
        except ScanStateConflict:
            pass

    async def get_record(
        self, owner: str, scan_id: UUID, *, for_deletion: bool = False
    ) -> PersistedScanRecord | None:
        row = await self._call("get_item", Key=_key(owner, scan_id), ConsistentRead=True)
        item = row.get("Item")
        if not item or (
            not for_deletion and not _visible(item, int(datetime.now(UTC).timestamp()))
        ):
            return None
        return _parse_record(owner, scan_id, item)

    async def claim_scan(
        self,
        owner: str,
        scan_id: UUID,
        *,
        worker_id: str,
        lease_token: str,
        lease_seconds: int,
        now: datetime | None = None,
    ) -> ClaimOutcome:
        now_dt = now or datetime.now(UTC)
        now_ts = int(now_dt.timestamp())
        record = await self.get_record(owner, scan_id)
        if record is None:
            return ClaimOutcome("missing")
        if record.status.state in TERMINAL_STATES:
            return ClaimOutcome("terminal", record)
        if (
            record.status.state == JobState.RUNNING
            and record.lease_expires_at is not None
            and record.lease_expires_at > now_ts
        ):
            return ClaimOutcome("busy", record)

        running = record.status.model_copy(
            update={"state": JobState.RUNNING, "started_at": record.status.started_at or now_dt}
        )
        lease_expires = now_ts + max(1, int(lease_seconds))
        values: dict[str, dict] = {
            ":running": {"S": JobState.RUNNING.value},
            ":status": {"S": running.model_dump_json()},
            ":worker_id": {"S": worker_id},
            ":lease_token": {"S": lease_token},
            ":lease_expires": {"N": str(lease_expires)},
            ":now": {"N": str(now_ts)},
            ":zero": {"N": "0"},
            ":one": {"N": "1"},
        }
        if record.status.state == JobState.QUEUED:
            condition = "attribute_not_exists(deleting) AND #state = :queued"
            values[":queued"] = {"S": JobState.QUEUED.value}
        elif record.lease_token is not None:
            condition = (
                "attribute_not_exists(deleting) AND #state = :running AND "
                "lease_token = :expected_token AND "
                "(attribute_not_exists(lease_expires_at) OR lease_expires_at <= :now)"
            )
            values[":expected_token"] = {"S": record.lease_token}
        else:
            condition = (
                "attribute_not_exists(deleting) AND #state = :running AND "
                "attribute_not_exists(lease_token) AND "
                "(attribute_not_exists(lease_expires_at) OR lease_expires_at <= :now)"
            )
        try:
            result = await self._call(
                "update_item",
                Key=_key(owner, scan_id),
                UpdateExpression=(
                    "SET #state = :running, #status = :status, worker_id = :worker_id, "
                    "lease_token = :lease_token, lease_expires_at = :lease_expires, "
                    "updated_at = :now, attempt_count = if_not_exists(attempt_count, :zero) + :one"
                ),
                ConditionExpression=condition,
                ExpressionAttributeNames={"#state": "state", "#status": "status"},
                ExpressionAttributeValues=values,
                ReturnValues="ALL_NEW",
            )
        except ScanStateConflict:
            latest = await self.get_record(owner, scan_id)
            if latest is None:
                return ClaimOutcome("missing")
            if latest.status.state in TERMINAL_STATES:
                return ClaimOutcome("terminal", latest)
            return ClaimOutcome("busy", latest)
        attrs = result.get("Attributes")
        updated = (
            _parse_record(owner, scan_id, attrs)
            if attrs
            else PersistedScanRecord(
                owner=owner,
                status=running,
                source_key=record.source_key,
                report_key=record.report_key,
                archive_sha256=record.archive_sha256,
                lease_token=lease_token,
                lease_expires_at=lease_expires,
                worker_id=worker_id,
                attempt_count=record.attempt_count + 1,
                enqueued_at=record.enqueued_at,
                updated_at=now_ts,
            )
        )
        prev_token = record.lease_token if record.status.state == JobState.RUNNING else None
        return ClaimOutcome("claimed", updated, previous_lease_token=prev_token)

    async def renew_lease(
        self,
        owner: str,
        scan_id: UUID,
        *,
        lease_token: str,
        lease_seconds: int,
        now: datetime | None = None,
    ) -> bool:
        now_ts = int((now or datetime.now(UTC)).timestamp())
        lease_expires = now_ts + max(1, int(lease_seconds))
        try:
            await self._call(
                "update_item",
                Key=_key(owner, scan_id),
                UpdateExpression="SET lease_expires_at = :lease_expires, updated_at = :now",
                ConditionExpression=(
                    "attribute_not_exists(deleting) AND #state = :running AND "
                    "lease_token = :lease_token"
                ),
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues={
                    ":lease_expires": {"N": str(lease_expires)},
                    ":now": {"N": str(now_ts)},
                    ":running": {"S": JobState.RUNNING.value},
                    ":lease_token": {"S": lease_token},
                },
            )
            return True
        except ScanStateConflict:
            return False

    async def release_lease(
        self,
        owner: str,
        scan_id: UUID,
        *,
        lease_token: str,
        now: datetime | None = None,
    ) -> bool:
        record = await self.get_record(owner, scan_id)
        if (
            record is None
            or record.status.state != JobState.RUNNING
            or record.lease_token != lease_token
        ):
            return False
        now_ts = int((now or datetime.now(UTC)).timestamp())
        queued = record.status.model_copy(update={"state": JobState.QUEUED, "started_at": None})
        try:
            await self._call(
                "update_item",
                Key=_key(owner, scan_id),
                UpdateExpression=(
                    "SET #state = :queued, #status = :status, updated_at = :now "
                    "REMOVE lease_token, lease_expires_at, worker_id"
                ),
                ConditionExpression=(
                    "attribute_not_exists(deleting) AND #state = :running AND "
                    "lease_token = :lease_token"
                ),
                ExpressionAttributeNames={"#state": "state", "#status": "status"},
                ExpressionAttributeValues={
                    ":queued": {"S": JobState.QUEUED.value},
                    ":status": {"S": queued.model_dump_json()},
                    ":now": {"N": str(now_ts)},
                    ":running": {"S": JobState.RUNNING.value},
                    ":lease_token": {"S": lease_token},
                },
            )
            return True
        except ScanStateConflict:
            return False

    async def complete_scan(
        self,
        owner: str,
        status: JobStatus,
        *,
        lease_token: str | None = None,
        report_key: str | None = None,
        allow_stale_reconcile: bool = False,
        now: datetime | None = None,
    ) -> bool:
        if status.state not in TERMINAL_STATES or status.finished_at is None:
            raise ValueError("Terminal scans require a terminal state and completion timestamp")
        if lease_token is None and not allow_stale_reconcile:
            raise ValueError("complete_scan requires lease_token or allow_stale_reconcile")
        now_ts = int((now or datetime.now(UTC)).timestamp())
        set_clauses = ["#state = :state", "#status = :status", "updated_at = :now"]
        values: dict[str, dict] = {
            ":state": {"S": status.state.value},
            ":status": {"S": status.model_dump_json()},
            ":now": {"N": str(now_ts)},
            ":running": {"S": JobState.RUNNING.value},
        }
        if status.available_results:
            target_key = (
                validate_report_key(owner, status.id, report_key)
                if report_key is not None
                else object_key(owner, status.id)
            )
            set_clauses.append("report_key = :report_key")
            values[":report_key"] = {"S": target_key}
        if self.settings.dynamodb_retention_days:
            expiration = status.finished_at + timedelta(days=self.settings.dynamodb_retention_days)
            set_clauses.append("expires_at = :expires_at")
            values[":expires_at"] = {"N": str(int(expiration.timestamp()))}

        if lease_token is not None:
            condition = (
                "attribute_not_exists(deleting) AND #state = :running AND "
                "lease_token = :lease_token"
            )
            values[":lease_token"] = {"S": lease_token}
        else:
            condition = (
                "attribute_not_exists(deleting) AND (#state = :queued OR "
                "(#state = :running AND "
                "(attribute_not_exists(lease_expires_at) OR lease_expires_at <= :now)))"
            )
            values[":queued"] = {"S": JobState.QUEUED.value}

        try:
            await self._call(
                "update_item",
                Key=_key(owner, status.id),
                UpdateExpression=(
                    f"SET {', '.join(set_clauses)} REMOVE lease_token, lease_expires_at, worker_id"
                ),
                ConditionExpression=condition,
                ExpressionAttributeNames={"#state": "state", "#status": "status"},
                ExpressionAttributeValues=values,
            )
            return True
        except ScanStateConflict:
            return False

    async def fail_scan(
        self,
        owner: str,
        status: JobStatus,
        *,
        expected_state: JobState | None = None,
        lease_token: str | None = None,
        now: datetime | None = None,
    ) -> bool:
        if status.state != JobState.FAILED or status.finished_at is None:
            raise ValueError("fail_scan requires FAILED state and completion timestamp")
        now_ts = int((now or datetime.now(UTC)).timestamp())
        set_clauses = ["#state = :failed", "#status = :status", "updated_at = :now"]
        values: dict[str, dict] = {
            ":failed": {"S": JobState.FAILED.value},
            ":status": {"S": status.model_dump_json()},
            ":now": {"N": str(now_ts)},
        }
        if self.settings.dynamodb_retention_days:
            expiration = status.finished_at + timedelta(days=self.settings.dynamodb_retention_days)
            set_clauses.append("expires_at = :expires_at")
            values[":expires_at"] = {"N": str(int(expiration.timestamp()))}

        if lease_token is not None:
            condition = (
                "attribute_not_exists(deleting) AND #state = :running AND "
                "lease_token = :lease_token"
            )
            values[":running"] = {"S": JobState.RUNNING.value}
            values[":lease_token"] = {"S": lease_token}
        elif expected_state is not None:
            if expected_state in TERMINAL_STATES:
                raise ValueError("Cannot fail an already terminal state")
            condition = "attribute_not_exists(deleting) AND #state = :expected_state"
            values[":expected_state"] = {"S": expected_state.value}
        else:
            condition = "attribute_not_exists(deleting) AND (#state = :queued OR #state = :running)"
            values[":queued"] = {"S": JobState.QUEUED.value}
            values[":running"] = {"S": JobState.RUNNING.value}

        try:
            await self._call(
                "update_item",
                Key=_key(owner, status.id),
                UpdateExpression=(
                    f"SET {', '.join(set_clauses)} REMOVE lease_token, lease_expires_at, worker_id"
                ),
                ConditionExpression=condition,
                ExpressionAttributeNames={"#state": "state", "#status": "status"},
                ExpressionAttributeValues=values,
            )
            return True
        except ScanStateConflict:
            return False
