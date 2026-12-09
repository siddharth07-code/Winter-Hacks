from __future__ import annotations

import os
import re
from datetime import datetime
from enum import StrEnum
from typing import Literal

from fastapi import UploadFile
from pydantic import UUID4, BaseModel, ConfigDict, Field, JsonValue, field_validator

from .assessment_models import FindingAssessment
from .models import CryptoFinding

_MIB = 1024 * 1024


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
    cors_origins: tuple[str, ...] = (
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:6001",
        "http://127.0.0.1:6001",
    )

    @field_validator("cors_origins")
    @classmethod
    def local_origins_only(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        validated = dict.fromkeys(origins)
        for origin in origins:
            match = re.fullmatch(
                r"(https?)://(localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?", origin
            )
            if not match or match[3] is not None and not 1 <= int(match[3]) <= 65535:
                raise ValueError("CORS origins must be explicit loopback HTTP(S) origins")
            if match[3] == "6001" and match[2] != "[::1]":
                alias = "127.0.0.1" if match[2] == "localhost" else "localhost"
                validated[f"{match[1]}://{alias}:6001"] = None
        return tuple(validated)

    @classmethod
    def from_env(cls) -> ApiSettings:
        values: dict[str, object] = {}
        for field in cls.model_fields:
            if (value := os.getenv(f"QYPHRA_API_{field.upper()}")) is not None:
                values[field] = (
                    tuple(origin.strip() for origin in value.split(",") if origin.strip())
                    if field == "cors_origins"
                    else value
                )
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
