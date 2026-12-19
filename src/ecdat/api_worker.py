from __future__ import annotations

import argparse
import logging
import os
import signal
import socket
import tempfile
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import anyio

from .api_artifacts import (
    ArtifactStorageError,
    S3Artifacts,
    SourceIntegrityError,
    StoredScan,
    attempt_object_key,
    object_key,
    source_object_key,
)
from .api_engine import JobOutcome, process_archive
from .api_jobs import Processor
from .api_models import TERMINAL_STATES, ApiSettings, Diagnostic, JobState, JobStatus
from .api_queue import (
    PoisonMessageError,
    QueueError,
    ReceivedMessage,
    ScanJobMessage,
    SqsScanQueue,
    backoff_seconds,
)
from .api_scan_repository import (
    DynamoScanRepository,
    PersistedScanRecord,
    ScanRepositoryError,
)

logger = logging.getLogger(__name__)


def _default_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:8]}"


def _diagnostic_status(
    base: JobStatus,
    code: str,
    message: str,
    *,
    now: datetime | None = None,
) -> JobStatus:
    return base.model_copy(
        update={
            "state": JobState.FAILED,
            "finished_at": now or datetime.now(UTC),
            "available_results": (),
            "diagnostics": (*base.diagnostics, Diagnostic(code=code, message=message)),
        }
    )


async def _find_committed_reports(
    owner: str,
    scan_id: UUID,
    lease_token: str | None,
    artifacts: S3Artifacts,
) -> tuple[str, StoredScan] | tuple[None, None]:
    candidates: list[str] = []
    if lease_token:
        with suppress(ValueError):
            candidates.append(attempt_object_key(owner, scan_id, lease_token))
    candidates.append(object_key(owner, scan_id))
    for key in candidates:
        stored = await artifacts.get(owner, scan_id, key=key)
        if stored is not None and stored.status.state in {JobState.COMPLETED, JobState.PARTIAL}:
            return key, stored
    return None, None


async def _promote_committed_reports(
    owner: str,
    scan_id: UUID,
    *,
    found_key: str,
    stored: StoredScan,
    target_token: str,
    lease_token: str | None,
    allow_stale_reconcile: bool,
    repository: DynamoScanRepository,
    artifacts: S3Artifacts,
    now: datetime | None = None,
) -> bool:
    target_key = attempt_object_key(owner, scan_id, target_token)
    if target_key != found_key:
        await artifacts.copy_key(owner, scan_id, found_key, target_key)
    committed = await repository.complete_scan(
        owner,
        stored.status,
        lease_token=lease_token,
        report_key=target_key,
        allow_stale_reconcile=allow_stale_reconcile,
        now=now,
    )
    if not committed and target_key != found_key:
        with suppress(ArtifactStorageError):
            await artifacts.delete_key(owner, scan_id, target_key)
    return committed


async def reconcile_scan(
    owner: str,
    scan_id: UUID,
    *,
    repository: DynamoScanRepository,
    artifacts: S3Artifacts,
    queue: SqsScanQueue | None = None,
    stale_scan_seconds: int = 120,
) -> PersistedScanRecord | None:
    """Reconcile stale QUEUED or expired RUNNING scans against S3 and SQS."""
    record = await repository.get_record(owner, scan_id)
    if record is None or record.status.state in TERMINAL_STATES:
        return record

    now = datetime.now(UTC)
    now_ts = int(now.timestamp())
    if record.status.state == JobState.RUNNING:
        if record.lease_expires_at is not None and record.lease_expires_at > now_ts:
            return record
        found_key, stored = await _find_committed_reports(
            owner, scan_id, record.lease_token, artifacts
        )
        if stored is not None and found_key is not None:
            committed = await _promote_committed_reports(
                owner,
                scan_id,
                found_key=found_key,
                stored=stored,
                target_token=str(uuid4()),
                lease_token=None,
                allow_stale_reconcile=True,
                repository=repository,
                artifacts=artifacts,
                now=now,
            )
            if committed:
                with suppress(ArtifactStorageError):
                    await artifacts.delete_source(owner, scan_id)
            return await repository.get_record(owner, scan_id)
        return record

    # QUEUED record: only reconcile if enqueued_at is missing and creation exceeds stale threshold.
    if record.enqueued_at is not None:
        return record
    age = (now - record.status.created_at).total_seconds()
    if age < stale_scan_seconds:
        return record

    found_key, stored = await _find_committed_reports(owner, scan_id, record.lease_token, artifacts)
    if stored is not None and found_key is not None:
        committed = await _promote_committed_reports(
            owner,
            scan_id,
            found_key=found_key,
            stored=stored,
            target_token=str(uuid4()),
            lease_token=None,
            allow_stale_reconcile=True,
            repository=repository,
            artifacts=artifacts,
            now=now,
        )
        if committed:
            with suppress(ArtifactStorageError):
                await artifacts.delete_source(owner, scan_id)
        return await repository.get_record(owner, scan_id)

    if await artifacts.source_exists(owner, scan_id):
        if queue is not None:
            with suppress(QueueError):
                await queue.enqueue(
                    ScanJobMessage(
                        scan_id=scan_id,
                        user_id=owner,
                        archive_sha256=record.archive_sha256,
                    )
                )
                await repository.mark_enqueued(owner, scan_id)
        return await repository.get_record(owner, scan_id)

    failed = _diagnostic_status(
        record.status,
        "staging_incomplete",
        "The scan archive could not be staged. Submit a new scan.",
        now=now,
    )
    await repository.fail_scan(owner, failed, expected_state=JobState.QUEUED, now=now)
    return await repository.get_record(owner, scan_id)


class _LeaseHeartbeat:
    def __init__(
        self,
        *,
        owner: str,
        scan_id: UUID,
        lease_token: str,
        receipt_handle: str,
        settings: ApiSettings,
        queue: SqsScanQueue,
        repository: DynamoScanRepository,
    ) -> None:
        self.owner = owner
        self.scan_id = scan_id
        self.lease_token = lease_token
        self.receipt_handle = receipt_handle
        self.settings = settings
        self.queue = queue
        self.repository = repository
        self.lease_lost = threading.Event()
        self._stop = threading.Event()
        interval = min(
            float(settings.sqs_heartbeat_interval),
            max(0.05, float(settings.sqs_visibility_timeout) / 3.0),
        )
        self._interval = interval
        self._thread = threading.Thread(
            target=self._run, name=f"qyphra-heartbeat-{scan_id}", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5.0)

    def _run(self) -> None:
        while not self._stop.wait(timeout=self._interval):
            if self._stop.is_set():
                return
            try:
                self.queue.change_visibility(
                    self.receipt_handle, self.settings.sqs_visibility_timeout
                )
            except QueueError:
                logger.warning("Failed to extend SQS visibility for scan %s", self.scan_id)
            try:
                renewed = anyio.run(
                    self._renew_db_lease,
                )
                if not renewed:
                    logger.warning("Lost DynamoDB lease for scan %s", self.scan_id)
                    self.lease_lost.set()
                    return
            except ScanRepositoryError:
                logger.warning("Failed to renew DynamoDB lease for scan %s", self.scan_id)

    async def _renew_db_lease(self) -> bool:
        return await self.repository.renew_lease(
            self.owner,
            self.scan_id,
            lease_token=self.lease_token,
            lease_seconds=self.settings.sqs_visibility_timeout,
        )


class ScanWorker:
    def __init__(
        self,
        settings: ApiSettings,
        *,
        artifacts: S3Artifacts | None = None,
        repository: DynamoScanRepository | None = None,
        queue: SqsScanQueue | None = None,
        process: Processor = process_archive,
        worker_id: str | None = None,
    ) -> None:
        if not settings.s3_bucket and artifacts is None:
            raise ValueError("Worker requires an S3 artifact bucket")
        if not settings.sqs_queue_url and queue is None:
            raise ValueError("Worker requires SQS_SCAN_QUEUE_URL")
        self.settings = settings
        self.artifacts = artifacts if artifacts is not None else S3Artifacts(settings)
        self.repository = repository if repository is not None else DynamoScanRepository(settings)
        self.queue = queue if queue is not None else SqsScanQueue(settings)
        self.process = process
        self.worker_id = worker_id or _default_worker_id()
        self._stop = threading.Event()
        self._active_lock = threading.Lock()
        self._active: dict[str, tuple[str, UUID, str]] = {}
        self._cleanup_lock = threading.Lock()
        self._pending_cleanup: deque[tuple[str, UUID, int]] = deque(maxlen=256)

    def _schedule_source_cleanup(self, owner: str, scan_id: UUID, *, attempt: int = 1) -> None:
        if attempt > self.settings.source_cleanup_retry_limit:
            return
        with self._cleanup_lock:
            if any(item[0] == owner and item[1] == scan_id for item in self._pending_cleanup):
                return
            self._pending_cleanup.append((owner, scan_id, attempt))

    async def _cleanup_source(self, owner: str, scan_id: UUID, *, attempt: int = 0) -> bool:
        try:
            await self.artifacts.delete_source(owner, scan_id)
            return True
        except ArtifactStorageError:
            logger.warning("Deferred source cleanup for scan %s (attempt %d)", scan_id, attempt + 1)
            self._schedule_source_cleanup(owner, scan_id, attempt=attempt + 1)
            return False

    def run_recovery_tick(self) -> tuple[int, int]:
        retried = 0
        with self._cleanup_lock:
            pending = list(self._pending_cleanup)
            self._pending_cleanup.clear()
        for owner, scan_id, attempt in pending:
            if self._stop.is_set():
                self._schedule_source_cleanup(owner, scan_id, attempt=attempt)
                break
            retried += 1
            anyio.run(self._cleanup_source_sync_wrapper, owner, scan_id, attempt)

        dlq_processed = 0
        if self.settings.sqs_dlq_url and not self._stop.is_set():
            dlq_processed = self.reconcile_dlq_once(
                wait_seconds=0,
                max_messages=self.settings.sqs_dlq_reconcile_max_messages,
            )
        return retried, dlq_processed

    async def _cleanup_source_sync_wrapper(self, owner: str, scan_id: UUID, attempt: int) -> None:
        await self._cleanup_source(owner, scan_id, attempt=attempt)

    def _recovery_loop(self) -> None:
        interval = float(self.settings.sqs_dlq_reconcile_interval)
        while not self._stop.wait(timeout=interval):
            if self._stop.is_set():
                return
            try:
                self.run_recovery_tick()
            except Exception:
                logger.warning("Background recovery tick failed in worker %s", self.worker_id)

    def request_shutdown(self) -> None:
        self._stop.set()

    def run_once(self, *, wait_seconds: int | None = None) -> str | None:
        messages = self.queue.receive(
            wait_seconds=wait_seconds,
            max_messages=1,
            visibility_timeout=self.settings.sqs_visibility_timeout,
        )
        if not messages:
            return None
        return anyio.run(self.process_message, messages[0])

    def _release_active_leases(self) -> None:
        with self._active_lock:
            items = list(self._active.items())
        for receipt_handle, (owner, scan_id, lease_token) in items:
            with suppress(QueueError):
                self.queue.change_visibility(receipt_handle, 0)
            with suppress(ScanRepositoryError):
                anyio.run(
                    self._release_lease_async,
                    owner,
                    scan_id,
                    lease_token,
                )

    async def _release_lease_async(self, owner: str, scan_id: UUID, lease_token: str) -> None:
        await self.repository.release_lease(owner, scan_id, lease_token=lease_token)

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once(wait_seconds=self.settings.sqs_wait_seconds)
            except QueueError:
                logger.warning("SQS receive failed in worker %s; backing off", self.worker_id)
                self._stop.wait(timeout=2.0)
            except Exception:
                logger.exception("Unexpected worker loop error in %s", self.worker_id)
                self._stop.wait(timeout=2.0)

    def run(self, *, concurrency: int | None = None) -> None:
        threads = max(1, concurrency if concurrency is not None else self.settings.workers)
        installed: dict[int, object] = {}
        is_main = threading.current_thread() is threading.main_thread()
        if is_main:
            for sig in (signal.SIGTERM, signal.SIGINT):
                installed[sig] = signal.getsignal(sig)
                signal.signal(sig, lambda _signum, _frame: self.request_shutdown())
        try:
            executor = ThreadPoolExecutor(max_workers=threads, thread_name_prefix="qyphra-worker")
            futures = [executor.submit(self._worker_loop) for _ in range(threads)]
            recovery_thread = threading.Thread(
                target=self._recovery_loop,
                name=f"qyphra-recovery-{self.worker_id}",
                daemon=True,
            )
            recovery_thread.start()
            while not self._stop.is_set():
                if all(future.done() for future in futures):
                    break
                self._stop.wait(timeout=0.5)
            deadline = time.monotonic() + float(self.settings.worker_shutdown_grace_seconds)
            for future in futures:
                remaining = max(0.0, deadline - time.monotonic())
                with suppress(TimeoutError):
                    future.result(timeout=remaining)
            if any(not future.done() for future in futures):
                self._release_active_leases()
            recovery_thread.join(timeout=2.0)
            executor.shutdown(wait=False, cancel_futures=True)
        finally:
            if is_main:
                for sig, prev in installed.items():
                    signal.signal(sig, prev)

    def reconcile_dlq_once(self, *, wait_seconds: int = 0, max_messages: int | None = None) -> int:
        if not self.settings.sqs_dlq_url:
            raise ValueError("DLQ reconciliation requires SQS_SCAN_DLQ_URL")
        limit = (
            self.settings.sqs_dlq_reconcile_max_messages
            if max_messages is None
            else max(1, max_messages)
        )
        processed = 0
        while processed < limit:
            batch_size = min(10, limit - processed)
            messages = self.queue.receive(
                wait_seconds=wait_seconds if processed == 0 else 0,
                max_messages=batch_size,
                queue_url=self.settings.sqs_dlq_url,
            )
            if not messages:
                break
            for msg in messages:
                anyio.run(self._reconcile_dlq_message, msg)
                processed += 1
        return processed

    async def _reconcile_dlq_message(self, received: ReceivedMessage) -> None:
        try:
            job = ScanJobMessage.parse_body(received.body)
        except PoisonMessageError:
            logger.error(
                "Deleting unparseable poison message %s from DLQ",
                received.message_id,
            )
            self.queue.delete(received.receipt_handle, queue_url=self.settings.sqs_dlq_url)
            return

        record = await self.repository.get_record(job.user_id, job.scan_id)
        if record is None:
            # No scan owns this delivery. Leave orphaned staging to its lifecycle policy.
            self.queue.delete(received.receipt_handle, queue_url=self.settings.sqs_dlq_url)
            return
        if record.status.state not in TERMINAL_STATES:
            if (
                record.status.state == JobState.RUNNING
                and record.lease_expires_at is not None
                and record.lease_expires_at > int(datetime.now(UTC).timestamp())
            ):
                return
            found_key, stored = await _find_committed_reports(
                job.user_id, job.scan_id, record.lease_token, self.artifacts
            )
            if stored is not None and found_key is not None:
                finalized = await _promote_committed_reports(
                    job.user_id,
                    job.scan_id,
                    found_key=found_key,
                    stored=stored,
                    target_token=str(uuid4()),
                    lease_token=None,
                    allow_stale_reconcile=True,
                    repository=self.repository,
                    artifacts=self.artifacts,
                )
            else:
                failed = _diagnostic_status(
                    record.status,
                    "dlq_exhausted",
                    "Scan processing exceeded retry limits and moved to the dead-letter queue.",
                )
                finalized = await self.repository.complete_scan(
                    job.user_id, failed, allow_stale_reconcile=True
                )
            if not finalized:
                # A concurrent claimant can win after the initial read.
                return
        if await self._cleanup_source(job.user_id, job.scan_id):
            self.queue.delete(received.receipt_handle, queue_url=self.settings.sqs_dlq_url)

    async def process_message(self, received: ReceivedMessage) -> str:
        try:
            msg = ScanJobMessage.parse_body(received.body)
        except PoisonMessageError:
            logger.error(
                "Poison SQS message %s on receive %d",
                received.message_id,
                received.receive_count,
            )
            with suppress(QueueError):
                self.queue.change_visibility(received.receipt_handle, 0)
            return (
                "poison_routed_dlq"
                if received.receive_count >= self.settings.sqs_max_receives
                else "poison_requeued"
            )

        record = await self.repository.get_record(msg.user_id, msg.scan_id)
        if record is None:
            logger.info("Discarding SQS message for missing or deleted scan %s", msg.scan_id)
            self.queue.delete(received.receipt_handle)
            return "discarded_missing"
        if record.status.state in TERMINAL_STATES:
            logger.info(
                "Ignoring duplicate/delayed message for terminal scan %s (%s)",
                msg.scan_id,
                record.status.state.value,
            )
            self.queue.delete(received.receipt_handle)
            return "already_terminal"
        if (
            msg.archive_sha256 is not None
            and record.archive_sha256 is not None
            and msg.archive_sha256 != record.archive_sha256
        ):
            logger.error("Checksum mismatch between SQS payload and scan %s", msg.scan_id)
            if received.receive_count >= self.settings.sqs_max_receives:
                failed = _diagnostic_status(
                    record.status,
                    "source_integrity_failed",
                    "The scan payload failed integrity verification. Submit a new scan.",
                )
                await self.repository.fail_scan(msg.user_id, failed)
            with suppress(QueueError):
                self.queue.change_visibility(received.receipt_handle, 0)
            return "poison_checksum_mismatch"
        expected_source = source_object_key(record.owner, record.status.id)
        if record.source_key is not None and record.source_key != expected_source:
            logger.error("Unexpected source key recorded for scan %s", msg.scan_id)
            failed = _diagnostic_status(
                record.status,
                "source_integrity_failed",
                "The staged archive location failed verification. Submit a new scan.",
            )
            await self.repository.fail_scan(msg.user_id, failed)
            self.queue.delete(received.receipt_handle)
            return "failed_integrity"

        lease_token = str(uuid4())
        claim = await self.repository.claim_scan(
            msg.user_id,
            msg.scan_id,
            worker_id=self.worker_id,
            lease_token=lease_token,
            lease_seconds=self.settings.sqs_visibility_timeout,
        )
        if claim.kind == "missing":
            self.queue.delete(received.receipt_handle)
            return "discarded_missing"
        if claim.kind == "terminal":
            self.queue.delete(received.receipt_handle)
            return "already_terminal"
        if claim.kind == "busy":
            now_ts = int(datetime.now(UTC).timestamp())
            remaining = (
                max(5, claim.record.lease_expires_at - now_ts + 30)
                if claim.record and claim.record.lease_expires_at is not None
                else 30
            )
            with suppress(QueueError):
                self.queue.change_visibility(received.receipt_handle, min(43200, remaining))
            return "busy_deferred"

        assert claim.record is not None
        claimed = claim.record
        heartbeat = _LeaseHeartbeat(
            owner=msg.user_id,
            scan_id=msg.scan_id,
            lease_token=lease_token,
            receipt_handle=received.receipt_handle,
            settings=self.settings,
            queue=self.queue,
            repository=self.repository,
        )
        with self._active_lock:
            self._active[received.receipt_handle] = (msg.user_id, msg.scan_id, lease_token)
        heartbeat.start()

        try:
            found_key, existing = await _find_committed_reports(
                msg.user_id, msg.scan_id, claim.previous_lease_token, self.artifacts
            )
            if existing is not None and found_key is not None:
                committed = await _promote_committed_reports(
                    msg.user_id,
                    msg.scan_id,
                    found_key=found_key,
                    stored=existing,
                    target_token=lease_token,
                    lease_token=lease_token,
                    allow_stale_reconcile=False,
                    repository=self.repository,
                    artifacts=self.artifacts,
                )
                if committed:
                    await self._cleanup_source(msg.user_id, msg.scan_id)
                heartbeat.stop()
                self.queue.delete(received.receipt_handle)
                return "reconciled_from_s3"

            with tempfile.TemporaryDirectory(prefix="qyphra-worker-") as tmp_dir:
                zip_path = Path(tmp_dir) / f"{msg.scan_id}.zip"
                expected_sha = claimed.archive_sha256 or msg.archive_sha256
                downloaded = await self.artifacts.download_source(
                    msg.user_id,
                    msg.scan_id,
                    zip_path,
                    expected_sha256=expected_sha,
                )
                if not downloaded:
                    failed = _diagnostic_status(
                        claimed.status,
                        "source_unavailable",
                        "The staged repository archive is unavailable. Submit a new scan.",
                    )
                    await self.repository.complete_scan(
                        msg.user_id, failed, lease_token=lease_token
                    )
                    heartbeat.stop()
                    self.queue.delete(received.receipt_handle)
                    return "failed_missing_source"

                outcome: JobOutcome = await anyio.to_thread.run_sync(
                    self.process, zip_path, self.settings
                )

            if heartbeat.lease_lost.is_set():
                return "lease_lost"

            state = JobState.FAILED
            if outcome.reports:
                state = JobState.PARTIAL if outcome.diagnostics else JobState.COMPLETED
            terminal = claimed.status.model_copy(
                update={
                    "state": state,
                    "finished_at": datetime.now(UTC),
                    "available_results": tuple(outcome.reports),
                    "diagnostics": outcome.diagnostics,
                }
            )

            attempt_key: str | None = None
            if outcome.reports:
                still_valid = await self.repository.renew_lease(
                    msg.user_id,
                    msg.scan_id,
                    lease_token=lease_token,
                    lease_seconds=self.settings.sqs_visibility_timeout,
                )
                if not still_valid or heartbeat.lease_lost.is_set():
                    return "lease_lost"
                attempt_key = attempt_object_key(msg.user_id, msg.scan_id, lease_token)
                await self.artifacts.put(msg.user_id, terminal, outcome.reports, key=attempt_key)

            committed = await self.repository.complete_scan(
                msg.user_id, terminal, lease_token=lease_token, report_key=attempt_key
            )
            if not committed:
                if attempt_key is not None:
                    with suppress(ArtifactStorageError):
                        await self.artifacts.delete_key(msg.user_id, msg.scan_id, attempt_key)
                heartbeat.stop()
                self.queue.delete(received.receipt_handle)
                return "conflict_ignored"

            await self._cleanup_source(msg.user_id, msg.scan_id)
            heartbeat.stop()
            self.queue.delete(received.receipt_handle)
            return state.value
        except SourceIntegrityError:
            heartbeat.stop()
            failed = _diagnostic_status(
                claimed.status,
                "source_integrity_failed",
                "The staged archive failed integrity verification. Submit a new scan.",
            )
            with suppress(ScanRepositoryError):
                await self.repository.complete_scan(msg.user_id, failed, lease_token=lease_token)
            await self._cleanup_source(msg.user_id, msg.scan_id)
            self.queue.delete(received.receipt_handle)
            return "failed_integrity"
        except Exception:
            heartbeat.stop()
            logger.exception(
                "Transient scan worker failure for %s (receive %d/%d)",
                msg.scan_id,
                received.receive_count,
                self.settings.sqs_max_receives,
            )
            if received.receive_count >= self.settings.sqs_max_receives:
                exhausted = _diagnostic_status(
                    claimed.status,
                    "worker_retries_exhausted",
                    "The scan failed after maximum worker retries. Submit a new scan.",
                )
                with suppress(ScanRepositoryError):
                    if not await self.repository.complete_scan(
                        msg.user_id, exhausted, lease_token=lease_token
                    ):
                        await self.repository.fail_scan(msg.user_id, exhausted)
                    await self._cleanup_source(msg.user_id, msg.scan_id)
                with suppress(QueueError):
                    self.queue.change_visibility(received.receipt_handle, 0)
                return "exhausted_to_dlq"

            with suppress(ScanRepositoryError):
                await self.repository.release_lease(
                    msg.user_id, msg.scan_id, lease_token=lease_token
                )
            delay = backoff_seconds(
                received.receive_count,
                base=self.settings.sqs_backoff_base_seconds,
                maximum=self.settings.sqs_backoff_max_seconds,
            )
            with suppress(QueueError):
                self.queue.change_visibility(received.receipt_handle, delay)
            return "retry_scheduled"
        finally:
            heartbeat.stop()
            with self._active_lock:
                self._active.pop(received.receipt_handle, None)


def main(
    argv: list[str] | None = None,
    *,
    prog: str = "qyphra-worker",
    concurrency: int | None = None,
    once: bool = False,
    reconcile_dlq: bool = False,
) -> int:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Run the Qyphra Amazon SQS scan worker.",
    )
    parser.add_argument("-c", "--concurrency", type=int, default=concurrency)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", default=once)
    mode.add_argument("--reconcile-dlq", action="store_true", default=reconcile_dlq)
    args = parser.parse_args(argv)
    if args.once and args.reconcile_dlq:
        parser.error("argument --reconcile-dlq: not allowed with argument --once")
    if args.concurrency is not None:
        if args.concurrency < 1:
            parser.error("argument --concurrency: must be at least 1")
        if args.once or args.reconcile_dlq:
            parser.error(
                "argument --concurrency: cannot be combined with --once or --reconcile-dlq"
            )

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = ApiSettings.from_env()
    if not settings.scan_worker_enabled:
        logger.error("Worker is disabled. Set QYPHRA_SCAN_WORKER_ENABLED=true to run.")
        return 2
    if not settings.s3_enabled or not settings.dynamodb_enabled or not settings.sqs_enabled:
        logger.error(
            "Worker requires QYPHRA_API_S3_ENABLED=true, "
            "QYPHRA_API_DYNAMODB_ENABLED=true, and QYPHRA_API_SQS_ENABLED=true."
        )
        return 2
    worker = ScanWorker(settings)
    if args.reconcile_dlq:
        worker.reconcile_dlq_once()
        return 0
    if args.once:
        worker.run_once()
        return 0
    worker.run(concurrency=args.concurrency)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
