from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from uuid import UUID

from .api_artifacts import ArtifactStorageError, S3Artifacts
from .api_engine import JobOutcome, failed_outcome
from .api_models import TERMINAL_STATES, ApiSettings, Artifact, Diagnostic, JobState, JobStatus
from .api_queue import ScanJobMessage, SqsScanQueue
from .api_scan_repository import (
    DynamoScanRepository,
    IdempotencyConflictError,
    ScanRepositoryError,
)


@dataclass(frozen=True, slots=True)
class JobRecord:
    status: JobStatus
    owner: str
    reports: dict[Artifact, bytes] = field(default_factory=dict)
    report_key: str | None = None


class JobStore(Protocol):
    async def get(self, job_id: UUID) -> JobRecord | None: ...

    async def save(self, record: JobRecord) -> None: ...


class MemoryJobStore:
    def __init__(self, retained_jobs: int) -> None:
        self._limit = retained_jobs
        self._records: dict[UUID, JobRecord] = {}
        self._terminal: OrderedDict[UUID, None] = OrderedDict()
        self._idempotency: dict[tuple[str, str], tuple[UUID, str]] = {}

    async def get(self, job_id: UUID) -> JobRecord | None:
        return self._records.get(job_id)

    def forget(self, job_id: UUID) -> None:
        self._records.pop(job_id, None)
        self._terminal.pop(job_id, None)

    async def reserve_idempotency(
        self, owner: str, idempotency_key: str, job_id: UUID, archive_sha256: str
    ) -> tuple[bool, UUID]:
        existing = self._idempotency.get((owner, idempotency_key))
        if existing is not None:
            existing_id, existing_sha = existing
            if existing_sha != archive_sha256:
                raise IdempotencyConflictError(
                    "Idempotency key was already used for a different archive."
                )
            if existing_id in self._records:
                return False, existing_id
        self._idempotency[(owner, idempotency_key)] = (job_id, archive_sha256)
        return True, job_id

    async def save(self, record: JobRecord) -> None:
        job_id = record.status.id
        self._records[job_id] = record
        if record.status.state in TERMINAL_STATES:
            self._terminal[job_id] = None
            self._terminal.move_to_end(job_id)
            while len(self._terminal) > self._limit:
                expired, _ = self._terminal.popitem(last=False)
                del self._records[expired]


Processor = Callable[[Path, ApiSettings], JobOutcome]


class JobManager:
    def __init__(
        self,
        settings: ApiSettings,
        directory: Path,
        store: JobStore,
        process: Processor,
        artifacts: S3Artifacts | None = None,
        repository: DynamoScanRepository | None = None,
        queue: SqsScanQueue | None = None,
    ) -> None:
        self.settings = settings
        self.directory = directory
        self.store = store
        self.artifacts = artifacts
        self.repository = repository
        self.queue = queue
        self._process = process
        self._capacity = settings.workers + settings.queued_jobs
        self._queue: asyncio.Queue[JobRecord] = asyncio.Queue(maxsize=self._capacity)
        self._reserved = 0
        self._workers = (
            [asyncio.create_task(self._worker()) for _ in range(settings.workers)]
            if queue is None
            else []
        )

    def reserve(self) -> bool:
        if self._reserved >= self._capacity:
            return False
        self._reserved += 1
        return True

    def release(self) -> None:
        self._reserved -= 1

    def upload_path(self, job_id: UUID) -> Path:
        return self.directory / f"{job_id}.zip"

    async def submit(
        self,
        job_id: UUID,
        owner: str,
        *,
        archive_sha256: str | None = None,
        idempotency_key: str | None = None,
    ) -> JobStatus:
        if idempotency_key is not None and archive_sha256 is not None:
            if self.repository is not None:
                created, existing_id = await self.repository.reserve_idempotency(
                    owner, idempotency_key, job_id, archive_sha256
                )
                if not created and (existing := await self.repository.get(owner, existing_id)):
                    return existing
                job_id = existing_id
            elif isinstance(self.store, MemoryJobStore):
                created, existing_id = await self.store.reserve_idempotency(
                    owner, idempotency_key, job_id, archive_sha256
                )
                if not created and (existing := await self.store.get(existing_id)):
                    return existing.status
        status = JobStatus(id=job_id, state=JobState.QUEUED, created_at=datetime.now(UTC))
        record = JobRecord(status, owner)
        await self._save(record)
        self._queue.put_nowait(record)
        return status

    async def submit_async(
        self,
        job_id: UUID,
        owner: str,
        upload_path: Path,
        archive_sha256: str,
        *,
        idempotency_key: str | None = None,
    ) -> JobStatus:
        if self.queue is None or self.artifacts is None or self.repository is None:
            raise RuntimeError("Asynchronous SQS submission requires S3, DynamoDB, and SQS")

        target_id = job_id
        if idempotency_key is not None:
            created, existing_id = await self.repository.reserve_idempotency(
                owner, idempotency_key, job_id, archive_sha256
            )
            if not created:
                existing = await self.repository.get_record(owner, existing_id)
                if existing is not None:
                    if (
                        existing.status.state == JobState.QUEUED
                        and existing.enqueued_at is None
                    ):
                        with suppress(ArtifactStorageError, ScanRepositoryError, Exception):
                            if not await self.artifacts.source_exists(owner, existing_id):
                                await self.artifacts.put_source(owner, existing_id, upload_path)
                            await self.queue.enqueue(
                                ScanJobMessage(
                                    scan_id=existing_id,
                                    user_id=owner,
                                    archive_sha256=archive_sha256,
                                )
                            )
                            await self.repository.mark_enqueued(owner, existing_id)
                    return existing.status
                target_id = existing_id

        status = JobStatus(id=target_id, state=JobState.QUEUED, created_at=datetime.now(UTC))
        try:
            source_key, _ = await self.artifacts.put_source(owner, target_id, upload_path)
        except Exception:
            with suppress(ArtifactStorageError):
                await self.artifacts.delete_source(owner, target_id)
            if idempotency_key is not None:
                with suppress(ScanRepositoryError):
                    await self.repository.release_idempotency(owner, idempotency_key, target_id)
            raise

        try:
            await self.repository.create_queued_scan(
                owner, status, source_key=source_key, archive_sha256=archive_sha256
            )
        except Exception:
            with suppress(ArtifactStorageError):
                await self.artifacts.delete_source(owner, target_id)
            if idempotency_key is not None:
                with suppress(ScanRepositoryError):
                    await self.repository.release_idempotency(owner, idempotency_key, target_id)
            raise

        try:
            await self.queue.enqueue(
                ScanJobMessage(
                    scan_id=target_id,
                    user_id=owner,
                    archive_sha256=archive_sha256,
                )
            )
        except Exception:
            failed = status.model_copy(
                update={
                    "state": JobState.FAILED,
                    "finished_at": datetime.now(UTC),
                    "diagnostics": (
                        Diagnostic(
                            code="queue_publish_failed",
                            message="The scan queue is temporarily unavailable. Retry.",
                        ),
                    ),
                }
            )
            with suppress(ScanRepositoryError):
                await self.repository.fail_scan(
                    owner, failed, expected_state=JobState.QUEUED
                )
            with suppress(ArtifactStorageError):
                await self.artifacts.delete_source(owner, target_id)
            if idempotency_key is not None:
                with suppress(ScanRepositoryError):
                    await self.repository.release_idempotency(owner, idempotency_key, target_id)
            raise

        with suppress(ScanRepositoryError):
            await self.repository.mark_enqueued(owner, target_id)
        return status

    async def _save(self, record: JobRecord) -> None:
        if self.repository is not None:
            await self.repository.save(record.owner, record.status)
        else:
            await self.store.save(record)

    async def _worker(self) -> None:
        while True:
            queued = await self._queue.get()
            running = queued.status.model_copy(
                update={"state": JobState.RUNNING, "started_at": datetime.now(UTC)}
            )
            path = self.upload_path(running.id)
            try:
                await self._save(JobRecord(running, queued.owner))
                outcome = await asyncio.to_thread(self._process, path, self.settings)
            except Exception:
                outcome = failed_outcome("scan_failed", "The repository could not be processed.")
            finally:
                try:
                    await asyncio.to_thread(path.unlink, missing_ok=True)
                except OSError:
                    pass
            try:
                await self._finish(running, queued.owner, outcome)
            finally:
                self.release()
                self._queue.task_done()

    async def _finish(self, running: JobStatus, owner: str, outcome: JobOutcome) -> None:
        state = JobState.FAILED
        if outcome.reports:
            state = JobState.PARTIAL if outcome.diagnostics else JobState.COMPLETED
        status = running.model_copy(
            update={
                "state": state,
                "finished_at": datetime.now(UTC),
                "available_results": tuple(outcome.reports),
                "diagnostics": outcome.diagnostics,
            }
        )
        try:
            if self.artifacts:
                try:
                    await self.artifacts.put(owner, status, outcome.reports)
                    if self.repository is not None:
                        await self.repository.save(owner, status)
                    elif isinstance(self.store, MemoryJobStore):
                        self.store.forget(status.id)
                    return
                except ArtifactStorageError:
                    logging.getLogger(__name__).error(
                        "Artifact persistence failed for %s", status.id
                    )
                    failure = failed_outcome(
                        "artifact_storage_failed", "Reports could not be saved. Submit a new scan."
                    )
                    status = status.model_copy(
                        update={
                            "state": JobState.FAILED,
                            "available_results": (),
                            "diagnostics": (*status.diagnostics, *failure.diagnostics),
                        }
                    )
                    await self._save(JobRecord(status, owner))
                    return
            await self._save(JobRecord(status, owner, outcome.reports))
        except Exception:
            logging.getLogger(__name__).error(
                "Final scan state could not be saved for %s", status.id
            )

    async def close(self) -> None:
        await self._queue.join()
        for worker in self._workers:
            worker.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
