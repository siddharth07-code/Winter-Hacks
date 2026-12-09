from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from uuid import UUID

from .api_engine import JobOutcome, failed_outcome
from .api_models import ApiSettings, Artifact, JobState, JobStatus

_TERMINAL = {JobState.COMPLETED, JobState.PARTIAL, JobState.FAILED}


@dataclass(frozen=True, slots=True)
class JobRecord:
    status: JobStatus
    reports: dict[Artifact, bytes] = field(default_factory=dict)


class JobStore(Protocol):
    async def get(self, job_id: UUID) -> JobRecord | None: ...

    async def save(self, record: JobRecord) -> None: ...


class MemoryJobStore:
    def __init__(self, retained_jobs: int) -> None:
        self._limit = retained_jobs
        self._records: dict[UUID, JobRecord] = {}
        self._terminal: OrderedDict[UUID, None] = OrderedDict()

    async def get(self, job_id: UUID) -> JobRecord | None:
        return self._records.get(job_id)

    async def save(self, record: JobRecord) -> None:
        job_id = record.status.id
        self._records[job_id] = record
        if record.status.state in _TERMINAL:
            self._terminal[job_id] = None
            self._terminal.move_to_end(job_id)
            while len(self._terminal) > self._limit:
                expired, _ = self._terminal.popitem(last=False)
                del self._records[expired]


Processor = Callable[[Path, ApiSettings], JobOutcome]


class JobManager:
    def __init__(
        self, settings: ApiSettings, directory: Path, store: JobStore, process: Processor
    ) -> None:
        self.settings = settings
        self.directory = directory
        self.store = store
        self._process = process
        self._capacity = settings.workers + settings.queued_jobs
        self._queue: asyncio.Queue[JobStatus] = asyncio.Queue(maxsize=self._capacity)
        self._reserved = 0
        self._workers = [asyncio.create_task(self._worker()) for _ in range(settings.workers)]

    def reserve(self) -> bool:
        if self._reserved >= self._capacity:
            return False
        self._reserved += 1
        return True

    def release(self) -> None:
        self._reserved -= 1

    def upload_path(self, job_id: UUID) -> Path:
        return self.directory / f"{job_id}.zip"

    async def submit(self, job_id: UUID) -> JobStatus:
        status = JobStatus(id=job_id, state=JobState.QUEUED, created_at=datetime.now(UTC))
        await self.store.save(JobRecord(status))
        self._queue.put_nowait(status)
        return status

    async def _worker(self) -> None:
        while True:
            queued = await self._queue.get()
            running = queued.model_copy(
                update={"state": JobState.RUNNING, "started_at": datetime.now(UTC)}
            )
            path = self.upload_path(running.id)
            try:
                await self.store.save(JobRecord(running))
                outcome = await asyncio.to_thread(self._process, path, self.settings)
            except Exception:
                outcome = failed_outcome("scan_failed", "The repository could not be processed.")
            finally:
                try:
                    await asyncio.to_thread(path.unlink, missing_ok=True)
                except OSError:
                    pass
            try:
                await self._finish(running, outcome)
            finally:
                self.release()
                self._queue.task_done()

    async def _finish(self, running: JobStatus, outcome: JobOutcome) -> None:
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
            await self.store.save(JobRecord(status, outcome.reports))
        except Exception:
            # A replaceable storage backend can fail without taking down the worker pool.
            return

    async def close(self) -> None:
        await self._queue.join()
        for worker in self._workers:
            worker.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
