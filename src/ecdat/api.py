from __future__ import annotations

import errno
import hashlib
import logging
import re
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi import Path as ApiPath
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import UUID4
from python_multipart import MultipartParser
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import parse_options_header
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import __version__
from .api_artifacts import ArtifactStorageError, S3Artifacts, StoredScan, object_key
from .api_auth import VerifyToken, configured_verifier
from .api_engine import process_archive
from .api_jobs import JobManager, JobRecord, JobStore, MemoryJobStore, Processor
from .api_models import (
    ApiSettings,
    Artifact,
    AssessmentResponse,
    CbomResponse,
    ErrorDetail,
    ErrorResponse,
    FindingGuidanceResponse,
    FindingsResponse,
    HealthResponse,
    JobState,
    JobStatus,
    ScanHistory,
    UploadLimitsResponse,
    ZipUpload,
    parse_host_value,
)
from .api_queue import QueueError, SqsScanQueue
from .api_scan_repository import (
    DynamoScanRepository,
    IdempotencyConflictError,
    ScanRepositoryError,
    ScanStateConflict,
)
from .api_worker import reconcile_scan
from .corpus_fetch import CorpusError
from .graph_models import GraphReport

_MULTIPART_ALLOWANCE = 64 * 1024
_CHUNK_SIZE = 64 * 1024
_ZIP_TYPES = {"application/zip", "application/x-zip-compressed"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, *, retry: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retry = retry


def _error(error: ApiError) -> JSONResponse:
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if error.status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if error.retry:
        headers["Retry-After"] = "1"
    body = ErrorResponse(error=ErrorDetail(code=error.code, message=error.message))
    return JSONResponse(body.model_dump(), status_code=error.status, headers=headers)


class LocalCors(CORSMiddleware):
    def preflight_response(self, request_headers: Headers) -> Response:
        result = super().preflight_response(request_headers)
        if result.status_code == 200:
            return result
        response = _error(
            ApiError(400, "invalid_preflight", "The CORS preflight is not supported.")
        )
        for name, value in result.headers.items():
            if name != "content-length" and name != "content-type":
                response.headers[name] = value
        return response


class UnexpectedApiErrors:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def track_response(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, track_response)
        except Exception:
            route = getattr(scope.get("route"), "path", None)
            method = scope["method"]
            logging.getLogger(__name__).error(
                "Unexpected API error",
                extra={
                    "event": "api.unexpected_error",
                    "http_method": method
                    if method in {"GET", "POST", "DELETE", "OPTIONS"}
                    else "OTHER",
                    "api_route": route
                    if any(item.path == route for item in router.routes)
                    else None,
                    "status_code": 500,
                    "response_started": started,
                },
            )
            if started:
                # End a partial response without propagating sensitive exception details.
                raise RuntimeError("Unexpected API failure after response start") from None
            await _error(ApiError(500, "internal_error", "The request could not be processed."))(
                scope, receive, send
            )


class LocalRequests:
    def __init__(
        self,
        app: ASGIApp,
        origins: tuple[str, ...],
        allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1", "[::1]"),
    ) -> None:
        self.app = app
        self.origins = frozenset(origins)
        self.allowed_hosts = frozenset(allowed_hosts)

    def _host_allowed(self, host: str, port: int | None) -> bool:
        if host in self.allowed_hosts:
            return True
        return port is not None and f"{host}:{port}" in self.allowed_hosts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        invalid_host = len(hosts) != 1
        host, port = ("", None)
        if not invalid_host:
            try:
                host, port = parse_host_value(hosts[0])
            except ValueError:
                invalid_host = True
        if invalid_host or not self._host_allowed(host, port):
            await _error(ApiError(400, "invalid_host", "Use a configured host for the API."))(
                scope, receive, send
            )
            return
        origins = headers.getlist("origin")
        origin = origins[0] if origins else None
        canonical_host = f"{host}:{port}" if port is not None else host
        self_origin = f"{scope.get('scheme', 'http')}://{canonical_host}"
        if len(origins) > 1 or (
            origin is not None and origin != self_origin and origin not in self.origins
        ):
            await _error(ApiError(403, "origin_denied", "This origin cannot access the API."))(
                scope, receive, send
            )
            return

        async def send_private(message: Message) -> None:
            if message["type"] == "http.response.start":
                outgoing = MutableHeaders(scope=message)
                outgoing["Cache-Control"] = "no-store"
                outgoing["X-Content-Type-Options"] = "nosniff"
            await send(message)

        await self.app(scope, receive, send_private)


def _too_large(limit: int) -> ApiError:
    return ApiError(
        413,
        "upload_too_large",
        f"The ZIP exceeds the upload limit of {limit:,} bytes. "
        "Remove generated files or split the repository.",
    )


async def _multipart_chunks(request: Request, limit: int) -> AsyncIterator[bytes]:
    _, options = parse_options_header(request.headers["content-type"])
    boundary = options.get(b"boundary", b"")
    invalid = ApiError(
        400, "invalid_request", "The multipart upload is malformed. Select the ZIP again."
    )
    invalid_file = ApiError(422, "invalid_upload", "Supply one ZIP in the multipart file field.")
    if not 1 <= len(boundary) <= 70:
        raise invalid

    pending: list[bytes] = []
    field = bytearray()
    value = bytearray()
    disposition = b""
    header_bytes = body_bytes = parts = 0
    complete = False

    def begin_part() -> None:
        nonlocal parts
        parts += 1
        if parts > 1:
            raise invalid_file

    def header_fragment(target: bytearray, data: bytes, start: int, end: int) -> None:
        nonlocal header_bytes
        header_bytes += end - start
        if header_bytes > 16 * 1024:
            raise invalid
        target.extend(data[start:end])

    def end_header() -> None:
        nonlocal disposition
        if field.lower() == b"content-disposition":
            if disposition:
                raise invalid
            disposition = bytes(value)
        field.clear()
        value.clear()

    def end_headers() -> None:
        kind, params = parse_options_header(disposition)
        if kind != b"form-data" or params.get(b"name") != b"file" or b"filename" not in params:
            raise invalid_file

    def part_data(data: bytes, start: int, end: int) -> None:
        pending.append(data[start:end])

    def end_body() -> None:
        nonlocal complete
        complete = True

    parser = MultipartParser(
        boundary,
        {
            "on_part_begin": begin_part,
            "on_header_field": lambda data, start, end: header_fragment(field, data, start, end),
            "on_header_value": lambda data, start, end: header_fragment(value, data, start, end),
            "on_header_end": end_header,
            "on_headers_finished": end_headers,
            "on_part_data": part_data,
            "on_end": end_body,
        },
    )
    try:
        async for chunk in request.stream():
            body_bytes += len(chunk)
            if body_bytes > limit + _MULTIPART_ALLOWANCE:
                raise _too_large(limit)
            for offset in range(0, len(chunk), _CHUNK_SIZE):
                parser.write(chunk[offset : offset + _CHUNK_SIZE])
                for piece in pending:
                    yield piece
                pending.clear()
        parser.finalize()
    except MultipartParseError:
        raise invalid from None
    if not complete or parts != 1:
        raise invalid


async def _receive_upload(request: Request, path: Path, limit: int) -> str:
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    multipart = content_type == "multipart/form-data"
    if not multipart and content_type not in _ZIP_TYPES:
        raise ApiError(
            415, "unsupported_media_type", "Send application/zip or a multipart file field."
        )
    lengths = request.headers.getlist("content-length")
    if lengths:
        if len(lengths) != 1 or not re.fullmatch(r"\d{1,20}", lengths[0], re.ASCII):
            raise ApiError(400, "invalid_request", "The request has an invalid Content-Length.")
        if int(lengths[0]) > limit + (_MULTIPART_ALLOWANCE if multipart else 0):
            raise _too_large(limit)

    chunks = _multipart_chunks(request, limit) if multipart else request.stream()
    total = 0
    hasher = hashlib.sha256()
    output = await anyio.open_file(path, "xb")
    try:
        async for chunk in chunks:
            total += len(chunk)
            if total > limit:
                raise _too_large(limit)
            hasher.update(chunk)
            await output.write(chunk)
    finally:
        with anyio.CancelScope(shield=True):
            await output.aclose()
    if total == 0:
        raise ApiError(400, "empty_upload", "Upload a non-empty ZIP archive.")
    return hasher.hexdigest()


def _jobs(request: Request) -> JobManager:
    return request.app.state.jobs


Manager = Annotated[JobManager, Depends(_jobs)]
_bearer = HTTPBearer(auto_error=False, scheme_name="CognitoAccessToken")


async def _owner(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    verify: VerifyToken | None = request.app.state.verify_token
    if (
        verify is not None
        and credentials is not None
        and len(request.headers.getlist("authorization")) == 1
        and len(credentials.credentials) <= 8192
    ):
        subject = await anyio.to_thread.run_sync(
            verify, credentials.credentials, limiter=request.app.state.auth_capacity
        )
        if subject:
            return subject
    raise ApiError(401, "authentication_required", "Sign in to access the scan workspace.")


Owner = Annotated[str, Depends(_owner)]
router = APIRouter(prefix="/api/v1")
_ERRORS = {
    code: {"model": ErrorResponse, "description": description}
    for code, description in {
        400: "Invalid request or empty upload.",
        401: "A valid Cognito access token is required.",
        403: "The request origin is outside the local allowlist.",
        404: "Unknown or evicted scan.",
        408: "The upload exceeded its time budget.",
        409: "The result is not available.",
        413: "The upload exceeded the size limit.",
        415: "Unsupported upload media type.",
        422: "Invalid request parameters or missing upload.",
        429: "The local queue is at capacity.",
        500: "The request could not be processed.",
        503: "Artifact storage is temporarily unavailable.",
        507: "Temporary upload storage is full.",
    }.items()
}
_RESULT_ERRORS = {code: _ERRORS[code] for code in (400, 401, 403, 404, 409, 422, 500, 503)}
_UPLOAD_SCHEMA = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {"schema": ZipUpload.model_json_schema()},
            "application/zip": {"schema": {"type": "string", "format": "binary"}},
        },
    },
}


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse()


@router.get(
    "/upload-limits",
    response_model=UploadLimitsResponse,
    responses={401: _ERRORS[401], 403: _ERRORS[403]},
)
async def upload_limits(jobs: Manager, owner: Owner) -> UploadLimitsResponse:
    return UploadLimitsResponse.model_validate(jobs.settings)


@router.post(
    "/scans",
    response_model=JobStatus,
    status_code=202,
    responses={
        202: {"headers": {"Location": {"schema": {"type": "string"}}}},
        **{code: _ERRORS[code] for code in (400, 401, 403, 408, 413, 415, 422, 429, 500, 503, 507)},
    },
    openapi_extra=_UPLOAD_SCHEMA,
)
async def create_scan(
    request: Request, response: Response, jobs: Manager, owner: Owner
) -> JobStatus:
    raw_idempotency = request.headers.getlist("idempotency-key")
    if len(raw_idempotency) > 1:
        raise ApiError(400, "invalid_request", "Provide at most one Idempotency-Key header.")
    idempotency_key = raw_idempotency[0].strip() if raw_idempotency else None
    if idempotency_key is not None and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", idempotency_key):
        raise ApiError(400, "invalid_request", "The Idempotency-Key header is invalid.")

    if not jobs.reserve():
        raise ApiError(429, "capacity_exceeded", "The local scan queue is full.", retry=True)
    job_id = uuid4()
    path = jobs.upload_path(job_id)
    keep_local = False
    try:
        with anyio.fail_after(jobs.settings.upload_timeout_seconds):
            archive_sha256 = await _receive_upload(request, path, jobs.settings.max_upload_bytes)
        if jobs.queue is not None:
            job = await jobs.submit_async(
                job_id,
                owner,
                path,
                archive_sha256,
                idempotency_key=idempotency_key,
            )
        else:
            job = await jobs.submit(
                job_id,
                owner,
                archive_sha256=archive_sha256,
                idempotency_key=idempotency_key,
            )
            keep_local = job.id == job_id
        response.headers["Location"] = f"/api/v1/scans/{job.id}"
        return job
    except TimeoutError:
        raise ApiError(408, "upload_timeout", "The upload exceeded its time budget.") from None
    except OSError as error:
        if error.errno not in {errno.ENOSPC, errno.EDQUOT}:
            raise
        raise ApiError(
            507, "storage_full", "Free space on the API server’s temporary drive and retry."
        ) from None
    except ClientDisconnect:
        raise ApiError(400, "upload_disconnected", "The upload was interrupted.") from None
    finally:
        if not keep_local:
            try:
                with anyio.CancelScope(shield=True), suppress(OSError):
                    await anyio.Path(path).unlink(missing_ok=True)
            finally:
                jobs.release()


def _scan_missing() -> ApiError:
    return ApiError(404, "scan_not_found", "The scan does not exist or has expired.")


@router.get("/scans", response_model=ScanHistory, responses=_RESULT_ERRORS)
async def scan_history(
    jobs: Manager,
    owner: Owner,
    cursor: UUID4 | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ScanHistory:
    if jobs.repository is None:
        return ScanHistory(persistent=False)
    history = await jobs.repository.history(owner, cursor, limit)
    if jobs.queue is not None and jobs.artifacts is not None:
        updated: list[JobStatus] = []
        for scan in history.scans:
            if scan.state in {JobState.QUEUED, JobState.RUNNING}:
                with suppress(ArtifactStorageError, ScanRepositoryError):
                    reconciled = await reconcile_scan(
                        owner,
                        scan.id,
                        repository=jobs.repository,
                        artifacts=jobs.artifacts,
                        queue=jobs.queue,
                        stale_scan_seconds=jobs.settings.stale_scan_seconds,
                    )
                    if reconciled is not None:
                        scan = reconciled.status
            updated.append(scan)
        return history.model_copy(update={"scans": tuple(updated)})
    return history


async def _record(id: UUID4, jobs: JobManager, owner: str) -> JobRecord | StoredScan:
    if jobs.repository is not None:
        persisted = await jobs.repository.get_record(owner, id)
        if persisted is None:
            raise _scan_missing()
        if (
            jobs.queue is not None
            and jobs.artifacts is not None
            and persisted.status.state in {JobState.QUEUED, JobState.RUNNING}
        ):
            with suppress(ArtifactStorageError, ScanRepositoryError):
                reconciled = await reconcile_scan(
                    owner,
                    id,
                    repository=jobs.repository,
                    artifacts=jobs.artifacts,
                    queue=jobs.queue,
                    stale_scan_seconds=jobs.settings.stale_scan_seconds,
                )
                if reconciled is not None:
                    persisted = reconciled
        return JobRecord(persisted.status, owner, report_key=persisted.report_key)
    record = await jobs.store.get(id)
    if record is not None:
        if record.owner != owner:
            raise _scan_missing()
        return record
    if jobs.artifacts and (stored := await jobs.artifacts.get(owner, id)):
        return stored
    raise _scan_missing()


@router.get("/scans/{id}", response_model=JobStatus, responses=_RESULT_ERRORS)
async def scan_status(id: UUID4, jobs: Manager, owner: Owner) -> JobStatus:
    return (await _record(id, jobs, owner)).status


@router.delete("/scans/{id}", status_code=204, responses=_RESULT_ERRORS)
async def delete_scan(id: UUID4, jobs: Manager, owner: Owner) -> Response:
    if jobs.repository is not None:
        persisted = await jobs.repository.get_record(owner, id, for_deletion=True)
        if persisted is None:
            raise _scan_missing()
        if persisted.status.state in {JobState.QUEUED, JobState.RUNNING}:
            raise ApiError(
                409, "scan_in_progress", "Wait for the scan to finish before deleting it."
            )
        try:
            await jobs.repository.begin_delete(owner, id)
        except ScanStateConflict:
            raise _scan_missing() from None
        assert jobs.artifacts is not None
        if persisted.report_key and persisted.report_key != object_key(owner, id):
            await jobs.artifacts.delete_key(owner, id, persisted.report_key)
        else:
            await jobs.artifacts.delete(owner, id)
        if jobs.queue is not None:
            await jobs.artifacts.delete_scan_attempts(owner, id)
            await jobs.artifacts.delete_source(owner, id)
        await jobs.repository.finish_delete(owner, id)
        return Response(status_code=204)
    record = await _record(id, jobs, owner)
    if record.status.state in {JobState.QUEUED, JobState.RUNNING}:
        raise ApiError(409, "scan_in_progress", "Wait for the scan to finish before deleting it.")
    if jobs.artifacts:
        await jobs.artifacts.delete(owner, id)
    if isinstance(jobs.store, MemoryJobStore):
        jobs.store.forget(id)
    elif not jobs.artifacts:
        raise ApiError(409, "deletion_unavailable", "This job store does not support deletion.")
    return Response(status_code=204)


async def _report_payload(id: UUID4, jobs: JobManager, owner: str, artifact: Artifact) -> bytes:
    record = await _record(id, jobs, owner)
    if record.status.state in {JobState.QUEUED, JobState.RUNNING}:
        raise ApiError(409, "result_not_ready", "The scan is still being processed.", retry=True)
    if jobs.repository is not None and artifact in record.status.available_results:
        assert jobs.artifacts is not None
        assert isinstance(record, JobRecord)
        stored = await jobs.artifacts.get(owner, id, key=record.report_key)
        payload = await jobs.artifacts.report(owner, stored, artifact) if stored else None
    elif isinstance(record, StoredScan):
        assert jobs.artifacts is not None
        payload = await jobs.artifacts.report(owner, record, artifact)
    else:
        payload = record.reports.get(artifact)
    if payload is None:
        raise ApiError(409, "result_unavailable", "This result is unavailable for the scan.")
    return payload


async def _result(id: UUID4, jobs: JobManager, owner: str, artifact: Artifact) -> Response:
    return Response(await _report_payload(id, jobs, owner, artifact), media_type="application/json")


@router.get("/scans/{id}/findings", response_model=FindingsResponse, responses=_RESULT_ERRORS)
async def findings(id: UUID4, jobs: Manager, owner: Owner) -> Response:
    return await _result(id, jobs, owner, Artifact.FINDINGS)


def _finding_guidance(
    payload: bytes, finding_id: str, corpus_directory: Path
) -> FindingGuidanceResponse:
    from .finding_guidance import guidance_for_findings
    from .retrieval import open_index

    report = FindingsResponse.model_validate_json(payload)
    finding = next((item for item in report.findings if item.finding_id == finding_id), None)
    if finding is None:
        raise ApiError(404, "finding_not_found", "This finding is unavailable for the scan.")
    try:
        index = open_index(corpus_directory)
    except (CorpusError, OSError):
        raise ApiError(
            503,
            "corpus_unavailable",
            "The local standards corpus is unavailable. Build or refresh its index and retry.",
        ) from None
    (row,) = guidance_for_findings(index, [finding])["findings"]
    return FindingGuidanceResponse.model_validate(row)


@router.get(
    "/scans/{id}/findings/{finding_id}/guidance",
    response_model=FindingGuidanceResponse,
    response_model_exclude_unset=True,
    responses={
        **_RESULT_ERRORS,
        429: _ERRORS[429],
        503: {"model": ErrorResponse, "description": "The local standards index is unavailable."},
    },
)
async def finding_guidance(
    id: UUID4,
    finding_id: Annotated[str, ApiPath(pattern=r"^ecdat-[0-9a-f]{16}$")],
    request: Request,
    jobs: Manager,
    owner: Owner,
) -> FindingGuidanceResponse:
    payload = await _report_payload(id, jobs, owner, Artifact.FINDINGS)
    capacity = request.app.state.guidance_capacity
    try:
        capacity.acquire_nowait()
    except anyio.WouldBlock:
        raise ApiError(
            429, "guidance_busy", "The local guidance reader is busy. Retry.", retry=True
        ) from None
    try:
        return await anyio.to_thread.run_sync(
            _finding_guidance, payload, finding_id, jobs.settings.corpus_directory
        )
    finally:
        capacity.release()


@router.get("/scans/{id}/assessment", response_model=AssessmentResponse, responses=_RESULT_ERRORS)
async def assessment(id: UUID4, jobs: Manager, owner: Owner) -> Response:
    return await _result(id, jobs, owner, Artifact.ASSESSMENT)


@router.get("/scans/{id}/graph", response_model=GraphReport, responses=_RESULT_ERRORS)
async def graph(id: UUID4, jobs: Manager, owner: Owner) -> Response:
    return await _result(id, jobs, owner, Artifact.GRAPH)


@router.get("/scans/{id}/cbom", response_model=CbomResponse, responses=_RESULT_ERRORS)
async def cbom(id: UUID4, jobs: Manager, owner: Owner) -> Response:
    return await _result(id, jobs, owner, Artifact.CBOM)


def create_app(
    settings: ApiSettings | None = None,
    *,
    store: JobStore | None = None,
    artifacts: S3Artifacts | None = None,
    repository: DynamoScanRepository | None = None,
    queue: SqsScanQueue | None = None,
    processor: Processor = process_archive,
    verify_token: VerifyToken | None = None,
) -> FastAPI:
    config = settings if settings is not None else ApiSettings.from_env()

    persistent = config.dynamodb_enabled or repository is not None
    has_artifacts = config.s3_enabled or artifacts is not None
    async_queue = config.sqs_enabled or queue is not None
    if store is not None and (persistent or has_artifacts or async_queue):
        raise ValueError("Cloud persistence cannot be combined with a custom local job store")
    if persistent and not has_artifacts:
        raise ValueError("DynamoDB persistence requires S3 to retain report payloads")
    if async_queue and (not persistent or not has_artifacts):
        raise ValueError("SQS scan processing requires both S3 and DynamoDB persistence")

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        with tempfile.TemporaryDirectory(prefix="qyphra-api-") as directory:
            job_store = store if store is not None else MemoryJobStore(config.retained_jobs)
            artifact_store = artifacts
            if artifact_store is None and config.s3_enabled:
                artifact_store = await anyio.to_thread.run_sync(S3Artifacts, config)
            scan_repository = repository
            if scan_repository is None and config.dynamodb_enabled:
                scan_repository = await anyio.to_thread.run_sync(DynamoScanRepository, config)
            scan_queue = queue
            if scan_queue is None and config.sqs_enabled:
                scan_queue = await anyio.to_thread.run_sync(SqsScanQueue, config)
            jobs = JobManager(
                config,
                Path(directory),
                job_store,
                processor,
                artifact_store,
                scan_repository,
                scan_queue,
            )
            application.state.jobs = jobs
            application.state.guidance_capacity = anyio.Semaphore(1)
            application.state.auth_capacity = anyio.CapacityLimiter(4)
            try:
                yield
            finally:
                await jobs.close()
                del application.state.jobs

    application = FastAPI(
        title="Qyphra local API",
        description="Static repository analysis. Submit a ZIP archive and poll for results.",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    application.add_middleware(UnexpectedApiErrors)
    application.add_middleware(
        LocalCors,
        allow_origins=list(config.cors_origins),
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "Authorization", "Idempotency-Key"],
        expose_headers=["Location", "Retry-After"],
    )
    application.add_middleware(
        LocalRequests, origins=config.cors_origins, allowed_hosts=config.allowed_hosts
    )

    @application.exception_handler(ArtifactStorageError)
    async def storage_error(_: Request, exc: ArtifactStorageError) -> JSONResponse:
        return _error(
            ApiError(503, "artifact_storage_unavailable", "Try again shortly.", retry=True)
        )

    @application.exception_handler(QueueError)
    async def queue_error(_: Request, exc: QueueError) -> JSONResponse:
        return _error(
            ApiError(
                503,
                "queue_unavailable",
                "Scan queue is temporarily unavailable. Try again.",
                retry=True,
            )
        )

    @application.exception_handler(IdempotencyConflictError)
    async def idempotency_error(_: Request, exc: IdempotencyConflictError) -> JSONResponse:
        return _error(
            ApiError(
                409,
                "idempotency_conflict",
                "Idempotency key was already used for a different archive.",
            )
        )

    @application.exception_handler(ScanRepositoryError)
    async def repository_error(_: Request, exc: ScanRepositoryError) -> JSONResponse:
        return _error(
            ApiError(
                503,
                "scan_metadata_unavailable",
                "Scan metadata is unavailable. Try again.",
                retry=True,
            )
        )

    @application.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _error(exc)

    @application.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return _error(ApiError(422, "invalid_request", "The request parameters are invalid."))

    @application.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _error(ApiError(404, "not_found", "The requested endpoint does not exist."))
        result = _error(
            ApiError(exc.status_code, "invalid_request", "The request could not be accepted.")
        )
        if exc.headers and (allow := exc.headers.get("Allow")):
            result.headers["Allow"] = allow
        return result

    application.include_router(router)
    application.state.verify_token = (
        verify_token if verify_token is not None else configured_verifier()
    )
    return application


app = create_app()
