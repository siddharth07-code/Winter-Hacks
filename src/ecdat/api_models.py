from __future__ import annotations

import asyncio
import ipaddress
import re
import threading
import weakref
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal

import anyio
from fastapi import UploadFile
from pydantic import UUID4, BaseModel, ConfigDict, Field, JsonValue, field_validator

from .assessment_models import EvidenceRole, FindingAssessment, Operation
from .local_env import root_environment
from .models import CryptoFinding

_MIB = 1024 * 1024
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]"})
_PORT_RE = re.compile(r"[1-9][0-9]{0,4}", re.ASCII)
_IPV6_HOST_RE = re.compile(r"^\[([^\]]+)\](?::([1-9][0-9]{0,4}))?$", re.ASCII)
_IPV4_CANDIDATE_RE = re.compile(r"[0-9]+(?:\.[0-9]+)*", re.ASCII)
_IPV4_QUAD_RE = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){3}", re.ASCII)
_DNS_LABEL_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
_DNS_TLD_RE = re.compile(r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
_ORIGIN_RE = re.compile(r"^([a-zA-Z]+)://(.+)$", re.ASCII)


def _is_public_ipv4(address: ipaddress.IPv4Address) -> bool:
    return (
        address.is_global
        and not address.is_private
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_unspecified
    )


def parse_host_value(raw: str) -> tuple[str, int | None]:
    """Parse and validate a loopback, DNS hostname, or public IPv4 host[:port] value."""
    if not raw or any(ch.isspace() or ch in "/?#@*\\" for ch in raw):
        raise ValueError("Host must be an explicit hostname or public IPv4 address")
    if raw.startswith("["):
        match = _IPV6_HOST_RE.fullmatch(raw)
        if not match:
            raise ValueError("Invalid bracketed IPv6 host")
        try:
            address = ipaddress.IPv6Address(match[1])
        except ValueError as exc:
            raise ValueError("Invalid bracketed IPv6 host") from exc
        if address != ipaddress.IPv6Address("::1"):
            raise ValueError("Only [::1] loopback IPv6 hosts are allowed")
        port = _parse_port(match[2]) if match[2] is not None else None
        return "[::1]", port
    if "[" in raw or "]" in raw or raw.count(":") > 1:
        raise ValueError("Invalid host syntax")
    host_part, _, port_part = raw.partition(":")
    port = _parse_port(port_part) if ":" in raw else None
    host = host_part.lower()
    if host == "localhost":
        return "localhost", port
    if _IPV4_CANDIDATE_RE.fullmatch(host):
        if not _IPV4_QUAD_RE.fullmatch(host):
            raise ValueError("IPv4 hosts must use dotted-quad notation")
        try:
            address = ipaddress.IPv4Address(host)
        except ValueError as exc:
            raise ValueError("Invalid IPv4 host") from exc
        if str(address) == "127.0.0.1" or _is_public_ipv4(address):
            return str(address), port
        raise ValueError("IPv4 hosts must be 127.0.0.1 or a public unicast IPv4 address")
    if len(host) > 253 or "." not in host or host.endswith("."):
        raise ValueError(
            "Host must be localhost, an explicit DNS hostname, or a public IPv4 address"
        )
    labels = host.split(".")
    valid_labels = all(_DNS_LABEL_RE.fullmatch(label) for label in labels[:-1])
    if not valid_labels or not _DNS_TLD_RE.fullmatch(labels[-1]):
        raise ValueError("Invalid DNS hostname")
    return host, port


def _parse_port(raw: str) -> int:
    if not _PORT_RE.fullmatch(raw):
        raise ValueError("Invalid TCP port")
    port = int(raw)
    if not 1 <= port <= 65535:
        raise ValueError("Invalid TCP port")
    return port


class LoopCapacityLimiter:
    """Provide a loop-scoped AnyIO CapacityLimiter safe across multiple threads/event loops."""

    def __init__(self, total_tokens: int) -> None:
        self._tokens = total_tokens
        self._lock = threading.Lock()
        self._limiters: weakref.WeakKeyDictionary[
            asyncio.AbstractEventLoop, anyio.CapacityLimiter
        ] = weakref.WeakKeyDictionary()

    def current(self) -> anyio.CapacityLimiter:
        loop = asyncio.get_running_loop()
        with self._lock:
            limiter = self._limiters.get(loop)
            if limiter is None:
                limiter = anyio.CapacityLimiter(self._tokens)
                self._limiters[loop] = limiter
            return limiter


class ApiSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_upload_bytes: int = Field(default=100 * _MIB, ge=1, le=1024 * _MIB)
    max_expanded_bytes: int = Field(default=512 * _MIB, ge=1, le=4096 * _MIB)
    max_file_bytes: int = Field(default=16 * _MIB, ge=1, le=64 * _MIB)
    max_files: int = Field(default=20_000, ge=1, le=50_000)
    max_archive_members: int = Field(default=50_000, ge=1, le=100_000)
    max_compression_ratio: int = Field(default=200, ge=1, le=1000)
    upload_timeout_seconds: float = Field(default=120, gt=0, le=600)
    workers: int = Field(default=2, ge=1, le=8)
    queued_jobs: int = Field(default=4, ge=0, le=32)
    retained_jobs: int = Field(default=8, ge=1, le=32)
    max_result_bytes: int = Field(default=12 * 1024 * 1024, ge=1, le=64 * 1024 * 1024)
    s3_enabled: bool = False
    s3_bucket: str = Field(default="", pattern=r"^[a-z0-9.-]*$")
    s3_region: str = "us-east-1"
    s3_connect_timeout: float = Field(default=3, gt=0, le=60)
    s3_read_timeout: float = Field(default=15, gt=0, le=120)
    s3_attempts: int = Field(default=3, ge=1, le=8)
    dynamodb_enabled: bool = False
    dynamodb_table: str = Field(default="qyphra-scans", pattern=r"^[A-Za-z0-9_.-]{3,255}$")
    dynamodb_region: str = "us-east-1"
    dynamodb_connect_timeout: float = Field(default=3, gt=0, le=60)
    dynamodb_read_timeout: float = Field(default=10, gt=0, le=120)
    dynamodb_attempts: int = Field(default=3, ge=1, le=8)
    dynamodb_retention_days: int = Field(default=0, ge=0, le=3650)
    sqs_enabled: bool = False
    sqs_queue_url: str = ""
    sqs_dlq_url: str = ""
    sqs_region: str = "us-east-1"
    sqs_connect_timeout: float = Field(default=3, gt=0, le=60)
    sqs_read_timeout: float = Field(default=25, gt=0, le=120)
    sqs_attempts: int = Field(default=3, ge=1, le=8)
    sqs_wait_seconds: int = Field(default=20, ge=0, le=20)
    sqs_visibility_timeout: int = Field(default=900, ge=1, le=43200)
    sqs_max_receives: int = Field(default=3, ge=1, le=100)
    sqs_heartbeat_interval: float = Field(default=60.0, gt=0, le=3600)
    sqs_backoff_base_seconds: int = Field(default=15, ge=1, le=3600)
    sqs_backoff_max_seconds: int = Field(default=900, ge=1, le=43200)
    sqs_dlq_reconcile_interval: float = Field(default=60.0, gt=0, le=3600)
    sqs_dlq_reconcile_max_messages: int = Field(default=10, ge=1, le=50)
    source_cleanup_retry_limit: int = Field(default=5, ge=1, le=50)
    stale_scan_seconds: int = Field(default=120, ge=5, le=86400)
    scan_worker_enabled: bool = False
    worker_shutdown_grace_seconds: float = Field(default=30.0, gt=0, le=600)
    corpus_directory: Path = Path(".qyphra-corpus")
    cors_origins: tuple[str, ...] = (
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:6001",
        "http://127.0.0.1:6001",
    )
    allowed_hosts: tuple[str, ...] = (
        "localhost",
        "127.0.0.1",
        "[::1]",
    )

    @field_validator("sqs_queue_url", "sqs_dlq_url")
    @classmethod
    def valid_sqs_url(cls, value: str) -> str:
        if not value:
            return ""
        if re.fullmatch(
            r"(?:https://sqs\.[a-z0-9-]+\.amazonaws\.com/\d{12}/[A-Za-z0-9_.-]{1,80}|"
            r"https?://(?:localhost|127\.0\.0\.1)(?::\d{1,5})?/[A-Za-z0-9_./-]{1,160})",
            value,
        ):
            return value
        raise ValueError("SQS queue URL must be an HTTPS AWS SQS URL or local loopback endpoint")

    @field_validator("cors_origins")
    @classmethod
    def valid_cors_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        validated: dict[str, None] = {}
        for origin in origins:
            if not origin or origin != origin.strip():
                raise ValueError("CORS origins must be explicit origins without extra whitespace")
            match = _ORIGIN_RE.fullmatch(origin)
            if not match:
                raise ValueError("CORS origins must include an explicit http or https scheme")
            scheme = match[1].lower()
            host, port = parse_host_value(match[2])
            is_loopback = host in _LOOPBACK_HOSTS
            if scheme not in {"http", "https"} or (scheme == "http" and not is_loopback):
                raise ValueError("Non-loopback CORS origins must use HTTPS")
            suffix = f":{port}" if port is not None else ""
            validated[f"{scheme}://{host}{suffix}"] = None
            if port == 6001 and host in {"localhost", "127.0.0.1"}:
                alias = "127.0.0.1" if host == "localhost" else "localhost"
                validated[f"{scheme}://{alias}:6001"] = None
        return tuple(validated)

    @field_validator("allowed_hosts")
    @classmethod
    def valid_allowed_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        validated: dict[str, None] = {}
        for entry in hosts:
            if not entry or entry != entry.strip():
                raise ValueError("Allowed hosts must not contain empty or padded values")
            host, port = parse_host_value(entry)
            validated[f"{host}:{port}" if port is not None else host] = None
        return tuple(validated)

    @classmethod
    def from_env(cls) -> ApiSettings:
        values: dict[str, object] = {}
        env = root_environment()
        for field in cls.model_fields:
            if (value := env.get(f"QYPHRA_API_{field.upper()}")) is not None:
                values[field] = (
                    tuple(item.strip() for item in value.split(",") if item.strip())
                    if field in {"cors_origins", "allowed_hosts"}
                    else value
                )
        values.setdefault("s3_bucket", env.get("S3_BUCKET_NAME") or "")
        values.setdefault("s3_region", env.get("AWS_REGION") or "us-east-1")
        values.setdefault("dynamodb_table", env.get("DYNAMODB_TABLE_NAME") or "qyphra-scans")
        values.setdefault("dynamodb_region", env.get("AWS_REGION") or "us-east-1")
        values.setdefault("sqs_queue_url", env.get("SQS_SCAN_QUEUE_URL") or "")
        values.setdefault("sqs_dlq_url", env.get("SQS_SCAN_DLQ_URL") or "")
        values.setdefault("sqs_region", env.get("AWS_REGION") or "us-east-1")
        if (worker_enabled := env.get("QYPHRA_SCAN_WORKER_ENABLED")) is not None:
            values.setdefault("scan_worker_enabled", worker_enabled)
        return cls.model_validate(values)


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class Artifact(StrEnum):
    FINDINGS = "findings"
    ASSESSMENT = "assessment"
    GRAPH = "graph"
    CBOM = "cbom"


class Diagnostic(BaseModel):
    model_config = ConfigDict(frozen=True)
    code: str
    message: str
    artifact: Artifact | None = None


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["qyphra"] = "qyphra"
    api_version: Literal["v1"] = "v1"


class UploadLimitsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    max_upload_bytes: int
    max_expanded_bytes: int
    max_file_bytes: int
    max_files: int
    max_archive_members: int
    max_compression_ratio: int
    upload_timeout_seconds: float


class ZipUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: UploadFile


class JobStatus(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: UUID4
    state: JobState
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    available_results: tuple[Artifact, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()


TERMINAL_STATES = frozenset({JobState.COMPLETED, JobState.PARTIAL, JobState.FAILED})


class ScanHistory(BaseModel):
    persistent: bool
    scans: tuple[JobStatus, ...] = ()
    next_cursor: UUID4 | None = None


class ScanSummary(BaseModel):
    scanned_files: int
    skipped_files: int
    findings: int
    errors: int


class FindingsResponse(BaseModel):
    schema_version: str
    generated_at: str
    root: Literal["."]
    summary: ScanSummary
    findings: list[CryptoFinding]
    errors: list[str]


class GuidanceObservation(BaseModel):
    algorithm: str
    library: str
    scanner_operation: str
    operation: Operation
    role: EvidenceRole
    configured_version: str | None = None
    setting: str | None = None
    setting_kind: str | None = None
    negotiated_version: None = None
    key_size_bits: int | None = None
    key_size_status: str | None = None
    declared_key_usage: str | None = None


class GuidanceSupport(BaseModel):
    level: str
    statement: str


class GuidanceEvidence(BaseModel):
    id: str
    excerpt: str
    source_id: str
    publication: str
    revision: str
    status: str
    superseded_by: str | None
    sha256: str
    section_id: str | None
    heading: str | None
    hierarchy: tuple[str, ...]
    page_start: int | None
    page_end: int | None
    citation_url: str
    start_char: int
    end_char: int
    retrieval_rank: int | None = None
    evidence_rank: int | None = None
    supports: list[GuidanceSupport]


class FindingGuidanceResponse(BaseModel):
    finding_id: str
    file: str
    line: int
    column: int
    observation: GuidanceObservation
    evidence_status: str
    evidence_reason: str | None
    evidence: list[GuidanceEvidence]
    conflicting_evidence: list[GuidanceEvidence]
    unknowns: list[str]
    status: Literal["recommendation", "manual_review"]
    reason: str
    action: str


class AssessmentSummary(ScanSummary):
    assessments: int
    human_review: int


class AssessmentResponse(BaseModel):
    schema_version: str
    policy_version: str
    summary: AssessmentSummary
    scan_errors: list[str]
    assessments: list[FindingAssessment]


class CbomResponse(BaseModel):
    schema_url: str = Field(alias="$schema")
    bomFormat: Literal["CycloneDX"]
    specVersion: Literal["1.6"]
    serialNumber: str
    version: int
    metadata: dict[str, JsonValue]
    components: list[dict[str, JsonValue]]
    dependencies: list[dict[str, JsonValue]]
