from __future__ import annotations

import errno
import re
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import UUID4
from python_multipart import MultipartParser
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import parse_options_header
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import __version__
from .api_engine import process_archive
from .api_jobs import JobManager, JobRecord, JobStore, MemoryJobStore, Processor
from .api_models import (
    ApiSettings,
    Artifact,
    AssessmentResponse,
    CbomResponse,
    ErrorDetail,
    ErrorResponse,
    FindingsResponse,
    HealthResponse,
    JobState,
    JobStatus,
    UploadLimitsResponse,
    ZipUpload,
)
from .graph_models import GraphReport

_LOCAL_HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::(\d{1,5}))?", re.I)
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


class LocalRequests:
    def __init__(self, app: ASGIApp, origins: tuple[str, ...]) -> None:
        self.app = app
        self.origins = frozenset(origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        host = hosts[0].lower() if len(hosts) == 1 else ""
        match = _LOCAL_HOST.fullmatch(host)
        if not match or match[1] is not None and not 1 <= int(match[1]) <= 65535:
            await _error(ApiError(400, "invalid_host", "Use a loopback host for the local API."))(
                scope, receive, send
            )
            return
        origins = headers.getlist("origin")
        origin = origins[0] if origins else None
        self_origin = f"{scope.get('scheme', 'http')}://{host}"
        if len(origins) > 1 or (
            origin is not None and origin != self_origin and origin not in self.origins
        ):
            await _error(
                ApiError(403, "origin_denied", "This origin cannot access the local API.")
            )(scope, receive, send)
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


async def _receive_upload(request: Request, path: Path, limit: int) -> None:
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
    output = await anyio.open_file(path, "xb")
    try:
        async for chunk in chunks:
            total += len(chunk)
            if total > limit:
                raise _too_large(limit)
            await output.write(chunk)
    finally:
        with anyio.CancelScope(shield=True):
            await output.aclose()
    if total == 0:
        raise ApiError(400, "empty_upload", "Upload a non-empty ZIP archive.")


def _jobs(request: Request) -> JobManager:
    return request.app.state.jobs


Manager = Annotated[JobManager, Depends(_jobs)]
router = APIRouter(prefix="/api/v1")
_ERRORS = {
    code: {"model": ErrorResponse, "description": description}
    for code, description in {
        400: "Invalid request or empty upload.",
        403: "The request origin is outside the local allowlist.",
        404: "Unknown or evicted scan.",
        408: "The upload exceeded its time budget.",
        409: "The result is not available.",
        413: "The upload exceeded the size limit.",
        415: "Unsupported upload media type.",
        422: "Invalid request parameters or missing upload.",
        429: "The local queue is at capacity.",
        500: "The request could not be processed.",
        507: "Temporary upload storage is full.",
    }.items()
}
_RESULT_ERRORS = {code: _ERRORS[code] for code in (400, 403, 404, 409, 422, 500)}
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


@router.get("/upload-limits", response_model=UploadLimitsResponse, responses={403: _ERRORS[403]})
async def upload_limits(jobs: Manager) -> UploadLimitsResponse:
    return UploadLimitsResponse.model_validate(jobs.settings)


@router.post(
    "/scans",
    response_model=JobStatus,
    status_code=202,
    responses={
        202: {"headers": {"Location": {"schema": {"type": "string"}}}},
        **{code: _ERRORS[code] for code in (400, 403, 408, 413, 415, 422, 429, 500, 507)},
    },
    openapi_extra=_UPLOAD_SCHEMA,
)
async def create_scan(request: Request, response: Response, jobs: Manager) -> JobStatus:
    if not jobs.reserve():
        raise ApiError(429, "capacity_exceeded", "The local scan queue is full.", retry=True)
    job_id = uuid4()
    path = jobs.upload_path(job_id)
    submitted = False
    try:
        with anyio.fail_after(jobs.settings.upload_timeout_seconds):
            await _receive_upload(request, path, jobs.settings.max_upload_bytes)
        job = await jobs.submit(job_id)
        submitted = True
        response.headers["Location"] = f"/api/v1/scans/{job_id}"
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
        if not submitted:
            try:
                with anyio.CancelScope(shield=True), suppress(OSError):
                    await anyio.Path(path).unlink(missing_ok=True)
            finally:
                jobs.release()


async def _record(id: UUID4, jobs: JobManager) -> JobRecord:
    record = await jobs.store.get(id)
    if record is None:
        raise ApiError(404, "scan_not_found", "The scan does not exist or has expired.")
    return record


@router.get("/scans/{id}", response_model=JobStatus, responses=_RESULT_ERRORS)
async def scan_status(id: UUID4, jobs: Manager) -> JobStatus:
    return (await _record(id, jobs)).status


async def _result(id: UUID4, jobs: JobManager, artifact: Artifact) -> Response:
    record = await _record(id, jobs)
    if record.status.state in {JobState.QUEUED, JobState.RUNNING}:
        raise ApiError(409, "result_not_ready", "The scan is still being processed.", retry=True)
    payload = record.reports.get(artifact)
    if payload is None:
        raise ApiError(409, "result_unavailable", "This result is unavailable for the scan.")
    return Response(payload, media_type="application/json")


@router.get("/scans/{id}/findings", response_model=FindingsResponse, responses=_RESULT_ERRORS)
async def findings(id: UUID4, jobs: Manager) -> Response:
    return await _result(id, jobs, Artifact.FINDINGS)


@router.get("/scans/{id}/assessment", response_model=AssessmentResponse, responses=_RESULT_ERRORS)
async def assessment(id: UUID4, jobs: Manager) -> Response:
    return await _result(id, jobs, Artifact.ASSESSMENT)


@router.get("/scans/{id}/graph", response_model=GraphReport, responses=_RESULT_ERRORS)
async def graph(id: UUID4, jobs: Manager) -> Response:
    return await _result(id, jobs, Artifact.GRAPH)


@router.get("/scans/{id}/cbom", response_model=CbomResponse, responses=_RESULT_ERRORS)
async def cbom(id: UUID4, jobs: Manager) -> Response:
    return await _result(id, jobs, Artifact.CBOM)


def create_app(
    settings: ApiSettings | None = None,
    *,
    store: JobStore | None = None,
    processor: Processor = process_archive,
) -> FastAPI:
    config = settings if settings is not None else ApiSettings.from_env()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        with tempfile.TemporaryDirectory(prefix="qyphra-api-") as directory:
            job_store = store if store is not None else MemoryJobStore(config.retained_jobs)
            jobs = JobManager(config, Path(directory), job_store, processor)
            application.state.jobs = jobs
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
    application.add_middleware(
        LocalCors,
        allow_origins=list(config.cors_origins),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        expose_headers=["Location", "Retry-After"],
    )
    application.add_middleware(LocalRequests, origins=config.cors_origins)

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

    @application.exception_handler(Exception)
    async def unexpected_error(_: Request, exc: Exception) -> JSONResponse:
        return _error(ApiError(500, "internal_error", "The request could not be processed."))

    application.include_router(router)
    return application


app = create_app()
