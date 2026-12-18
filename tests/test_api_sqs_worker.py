from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from test_api import _BASE_URL, _submit, _zip

from ecdat.api import create_app
from ecdat.api_artifacts import S3Artifacts, object_key, source_object_key
from ecdat.api_engine import JobOutcome, process_archive
from ecdat.api_models import TERMINAL_STATES, ApiSettings, Artifact, JobState, JobStatus
from ecdat.api_queue import ScanJobMessage, SqsScanQueue, backoff_seconds
from ecdat.api_scan_repository import DynamoScanRepository, ScanStateConflict
from ecdat.api_worker import ScanWorker, reconcile_scan
from ecdat.api_worker import main as worker_main
from ecdat.cli import build_parser


class FullMockS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.metadata: dict[str, dict[str, str]] = {}
        self.failure: str | None = None
        self.lock = threading.Lock()

    def put_object(self, *, Key, Body, ServerSideEncryption, Metadata=None, **kwargs):
        if self.failure == "write":
            raise RuntimeError("private s3 write diagnostic")
        assert ServerSideEncryption == "AES256"
        data = Body.read() if hasattr(Body, "read") else bytes(Body)
        with self.lock:
            self.objects[Key] = data
            self.metadata[Key] = dict(Metadata or {})
        return {"ETag": f'"{hashlib.md5(data).hexdigest()}"'}

    def upload_fileobj(self, fileobj, bucket, key, ExtraArgs=None):
        extra = dict(ExtraArgs or {})
        self.put_object(
            Key=key,
            Body=fileobj,
            ServerSideEncryption=extra.get("ServerSideEncryption", "AES256"),
            Metadata=extra.get("Metadata"),
        )

    def get_object(self, *, Key, Range=None, **kwargs):
        if self.failure == "read":
            raise RuntimeError("private s3 read diagnostic")
        with self.lock:
            if Key not in self.objects:
                raise ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
            payload = self.objects[Key]
        if Range is not None:
            first, last = map(int, Range.removeprefix("bytes=").split("-"))
            payload = payload[first : last + 1]
        return {
            "Body": io.BytesIO(payload),
            "ETag": f'"{hashlib.md5(self.objects[Key]).hexdigest()}"',
        }

    def list_objects_v2(self, *, Prefix, MaxKeys, **kwargs):
        assert MaxKeys == 1
        with self.lock:
            keys = [{"Key": key} for key in self.objects if key == Prefix]
        return {"Contents": keys}

    def delete_object(self, *, Key, **kwargs):
        if self.failure == "delete":
            raise RuntimeError("private s3 delete diagnostic")
        with self.lock:
            self.objects.pop(Key, None)
            self.metadata.pop(Key, None)


class FullMockDynamo:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict] = {}
        self.lock = threading.Lock()
        self.fail: str | None = None

    @staticmethod
    def _key(row: dict) -> tuple[str, str]:
        return row["user_id"]["S"], row["scan_id"]["S"]

    @staticmethod
    def _conflict(operation: str) -> None:
        raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, operation)

    def put_item(
        self,
        *,
        Item,
        ConditionExpression="",
        ExpressionAttributeValues=None,
        **kwargs,
    ):
        if self.fail == "write":
            raise RuntimeError("private dynamodb write diagnostic")
        values = ExpressionAttributeValues or {}
        key = self._key(Item)
        with self.lock:
            current = self.items.get(key)
            if current is not None:
                if (
                    "deleting" in current
                    and "attribute_not_exists(deleting)" in ConditionExpression
                ):
                    self._conflict("PutItem")
                if "attribute_not_exists(scan_id)" in ConditionExpression:
                    if "expires_at <= :now" in ConditionExpression:
                        now = int(values[":now"]["N"])
                        if int(current["expires_at"]["N"]) > now:
                            self._conflict("PutItem")
                    elif ":same" not in values or current.get("status") != values[":same"]:
                        self._conflict("PutItem")
                elif ConditionExpression:
                    allowed = (
                        (":same" in values and current.get("status") == values[":same"])
                        or (":previous" in values and current.get("state") == values[":previous"])
                        or (":queued" in values and current.get("state") == values[":queued"])
                    )
                    if not allowed:
                        self._conflict("PutItem")
            self.items[key] = dict(Item)
        return {}

    def get_item(self, *, Key, ConsistentRead=False, **kwargs):
        assert ConsistentRead
        if self.fail == "read":
            raise RuntimeError("private dynamodb read diagnostic")
        with self.lock:
            item = self.items.get(self._key(Key))
            return {"Item": dict(item)} if item else {}

    def query(
        self,
        *,
        KeyConditionExpression,
        ExpressionAttributeValues,
        FilterExpression,
        Limit,
        ConsistentRead,
        ScanIndexForward,
        ExclusiveStartKey=None,
        **kwargs,
    ):
        assert KeyConditionExpression == "user_id = :owner"
        assert ConsistentRead and not ScanIndexForward
        owner = ExpressionAttributeValues[":owner"]["S"]
        now = int(ExpressionAttributeValues[":now"]["N"])
        cursor = self._key(ExclusiveStartKey)[1] if ExclusiveStartKey else None
        with self.lock:
            rows = sorted(
                (key for key in self.items if key[0] == owner and (not cursor or key[1] < cursor)),
                reverse=True,
            )
            items = [
                dict(row)
                for key in rows[:Limit]
                if "deleting" not in (row := self.items[key])
                and ("expires_at" not in row or int(row["expires_at"]["N"]) > now)
            ]
        result: dict = {"Items": items}
        if len(rows) > Limit:
            result["LastEvaluatedKey"] = {
                "user_id": {"S": owner},
                "scan_id": {"S": rows[Limit - 1][1]},
            }
        return result

    def update_item(
        self,
        *,
        Key,
        UpdateExpression,
        ConditionExpression="",
        ExpressionAttributeNames=None,
        ExpressionAttributeValues=None,
        ReturnValues=None,
        **kwargs,
    ):
        if self.fail == "write":
            raise RuntimeError("private dynamodb update diagnostic")
        names = ExpressionAttributeNames or {}
        values = ExpressionAttributeValues or {}
        key = self._key(Key)
        with self.lock:
            row = self.items.get(key)
            if row is None:
                self._conflict("UpdateItem")
            if "deleting" in row and "attribute_not_exists(deleting)" in ConditionExpression:
                self._conflict("UpdateItem")
            if "#state IN" in ConditionExpression:
                if row["state"]["S"] not in TERMINAL_STATES:
                    self._conflict("UpdateItem")
            if (
                "#state = :queued" in ConditionExpression
                and "#state = :running" not in ConditionExpression
            ):
                if row["state"]["S"] != values[":queued"]["S"]:
                    self._conflict("UpdateItem")
            if "#state = :expected_state" in ConditionExpression:
                if row["state"]["S"] != values[":expected_state"]["S"]:
                    self._conflict("UpdateItem")
            if "(#state = :queued OR #state = :running)" in ConditionExpression:
                if row["state"]["S"] not in {"queued", "running"}:
                    self._conflict("UpdateItem")
            if "#state = :running AND lease_token = :lease_token" in ConditionExpression:
                if (
                    row["state"]["S"] != "running"
                    or row.get("lease_token", {}).get("S") != values[":lease_token"]["S"]
                ):
                    self._conflict("UpdateItem")
            if "lease_token = :expected_token" in ConditionExpression:
                if (
                    row["state"]["S"] != "running"
                    or row.get("lease_token", {}).get("S") != values[":expected_token"]["S"]
                    or (
                        "lease_expires_at" in row
                        and int(row["lease_expires_at"]["N"]) > int(values[":now"]["N"])
                    )
                ):
                    self._conflict("UpdateItem")
            if "attribute_not_exists(lease_token)" in ConditionExpression:
                if (
                    row["state"]["S"] != "running"
                    or "lease_token" in row
                    or (
                        "lease_expires_at" in row
                        and int(row["lease_expires_at"]["N"]) > int(values[":now"]["N"])
                    )
                ):
                    self._conflict("UpdateItem")
            if "(#state = :queued OR (#state = :running" in ConditionExpression:
                now = int(values[":now"]["N"])
                state = row["state"]["S"]
                if state not in {"queued", "running"}:
                    self._conflict("UpdateItem")
                if (
                    state == "running"
                    and "lease_expires_at" in row
                    and int(row["lease_expires_at"]["N"]) > now
                ):
                    self._conflict("UpdateItem")

            updated = dict(row)
            set_part, _, remove_part = UpdateExpression.partition(" REMOVE ")
            if set_part.startswith("SET "):
                for clause in re.split(r",\s*(?=[#A-Za-z_]+\s*=)", set_part[4:]):
                    lhs, rhs = [part.strip() for part in clause.split("=", 1)]
                    attr_name = names.get(lhs, lhs)
                    if rhs == "if_not_exists(attempt_count, :zero) + :one":
                        prev = int(updated.get("attempt_count", values[":zero"])["N"])
                        updated[attr_name] = {"N": str(prev + int(values[":one"]["N"]))}
                    elif rhs in values:
                        updated[attr_name] = dict(values[rhs])
                    elif rhs == ":true":
                        updated[attr_name] = {"BOOL": True}
            if remove_part:
                for attr in remove_part.split(", "):
                    updated.pop(attr.strip(), None)
            self.items[key] = updated
            if ReturnValues == "ALL_NEW":
                return {"Attributes": dict(updated)}
        return {}

    def delete_item(
        self,
        *,
        Key,
        ConditionExpression="",
        ExpressionAttributeValues=None,
        **kwargs,
    ):
        if self.fail == "delete":
            raise RuntimeError("private dynamodb delete diagnostic")
        values = ExpressionAttributeValues or {}
        key = self._key(Key)
        with self.lock:
            row = self.items.get(key)
            if row is not None:
                if "deleting = :true" in ConditionExpression and "deleting" not in row:
                    self._conflict("DeleteItem")
                if "target_scan_id = :target" in ConditionExpression:
                    if row.get("target_scan_id") != values[":target"]:
                        self._conflict("DeleteItem")
            self.items.pop(key, None)
        return {}


class _InMemorySqsEntry:
    def __init__(self, message_id: str, body: str, now: float) -> None:
        self.message_id = message_id
        self.body = body
        self.receive_count = 0
        self.visible_at = now
        self.sent_ms = int(now * 1000)
        self.active_handle: str | None = None


class FullMockSqs:
    def __init__(
        self,
        primary_url: str,
        dlq_url: str,
        *,
        default_visibility: int = 900,
        max_receives: int = 3,
    ) -> None:
        self.primary_url = primary_url
        self.dlq_url = dlq_url
        self.default_visibility = default_visibility
        self.max_receives = max_receives
        self.queues: dict[str, list[_InMemorySqsEntry]] = {primary_url: [], dlq_url: []}
        self.handles: dict[str, tuple[str, _InMemorySqsEntry]] = {}
        self.now = time.monotonic()
        self.lock = threading.Lock()
        self.fail_send = False
        self.visibility_updates: list[tuple[str, int]] = []
        self.wait_times_seen: list[int] = []
        self.deleted_handles: list[str] = []

    def advance(self, seconds: float) -> None:
        with self.lock:
            self.now += seconds
            self._route_expired_to_dlq_locked()

    def _route_expired_to_dlq_locked(self) -> None:
        primary = self.queues[self.primary_url]
        kept: list[_InMemorySqsEntry] = []
        for entry in primary:
            if (
                entry.receive_count >= self.max_receives
                and entry.visible_at <= self.now
                and entry.active_handle is not None
            ):
                entry.active_handle = None
                dlq_entry = _InMemorySqsEntry(entry.message_id, entry.body, self.now)
                self.queues[self.dlq_url].append(dlq_entry)
            else:
                kept.append(entry)
        self.queues[self.primary_url] = kept

    def send_message(self, *, QueueUrl: str, MessageBody: str):
        if self.fail_send:
            raise RuntimeError("private sqs send diagnostic")
        with self.lock:
            msg_id = str(uuid4())
            self.queues[QueueUrl].append(_InMemorySqsEntry(msg_id, MessageBody, self.now))
            return {"MessageId": msg_id}

    def receive_message(
        self,
        *,
        QueueUrl: str,
        MaxNumberOfMessages: int = 1,
        WaitTimeSeconds: int = 0,
        VisibilityTimeout: int | None = None,
        MessageSystemAttributeNames=None,
    ):
        assert MessageSystemAttributeNames == ["ApproximateReceiveCount", "SentTimestamp"]
        self.wait_times_seen.append(WaitTimeSeconds)
        timeout = self.default_visibility if VisibilityTimeout is None else VisibilityTimeout
        with self.lock:
            self._route_expired_to_dlq_locked()
            selected = []
            for entry in self.queues[QueueUrl]:
                if entry.visible_at <= self.now:
                    entry.receive_count += 1
                    handle = str(uuid4())
                    entry.active_handle = handle
                    entry.visible_at = self.now + timeout
                    self.handles[handle] = (QueueUrl, entry)
                    selected.append(
                        {
                            "MessageId": entry.message_id,
                            "ReceiptHandle": handle,
                            "Body": entry.body,
                            "Attributes": {
                                "ApproximateReceiveCount": str(entry.receive_count),
                                "SentTimestamp": str(entry.sent_ms),
                            },
                        }
                    )
                    if len(selected) >= MaxNumberOfMessages:
                        break
            return {"Messages": selected}

    def change_message_visibility(
        self, *, QueueUrl: str, ReceiptHandle: str, VisibilityTimeout: int
    ):
        with self.lock:
            self.visibility_updates.append((ReceiptHandle, VisibilityTimeout))
            target = self.handles.get(ReceiptHandle)
            if target is None:
                raise ClientError(
                    {"Error": {"Code": "ReceiptHandleIsInvalid"}}, "ChangeMessageVisibility"
                )
            _, entry = target
            entry.visible_at = self.now + VisibilityTimeout
            self._route_expired_to_dlq_locked()
        return {}

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str):
        with self.lock:
            self.deleted_handles.append(ReceiptHandle)
            target = self.handles.pop(ReceiptHandle, None)
            if target is None:
                return {}
            url, entry = target
            self.queues[url] = [item for item in self.queues[url] if item is not entry]
        return {}


_PRIMARY_URL = "https://sqs.us-east-1.amazonaws.com/657372248042/qyphra-scan-jobs"
_DLQ_URL = "https://sqs.us-east-1.amazonaws.com/657372248042/qyphra-scan-dlq"


def _settings(**overrides) -> ApiSettings:
    defaults = {
        "s3_enabled": True,
        "s3_bucket": "qyphra-scan-artifacts-657372248042",
        "dynamodb_enabled": True,
        "dynamodb_table": "qyphra-scans",
        "sqs_enabled": True,
        "sqs_queue_url": _PRIMARY_URL,
        "sqs_dlq_url": _DLQ_URL,
        "sqs_wait_seconds": 20,
        "sqs_visibility_timeout": 900,
        "sqs_max_receives": 3,
        "sqs_backoff_base_seconds": 10,
        "sqs_backoff_max_seconds": 120,
        "scan_worker_enabled": True,
    }
    defaults.update(overrides)
    return ApiSettings(**defaults)


def _bundle(settings: ApiSettings | None = None):
    cfg = settings or _settings()
    s3_client = FullMockS3()
    db_client = FullMockDynamo()
    sqs_client = FullMockSqs(
        cfg.sqs_queue_url,
        cfg.sqs_dlq_url,
        default_visibility=cfg.sqs_visibility_timeout,
        max_receives=cfg.sqs_max_receives,
    )
    artifacts = S3Artifacts(cfg, client=s3_client)
    repository = DynamoScanRepository(cfg, client=db_client)
    queue = SqsScanQueue(cfg, client=sqs_client)
    return cfg, s3_client, db_client, sqs_client, artifacts, repository, queue


def _make_app(cfg, artifacts, repository, queue):
    return create_app(
        cfg,
        artifacts=artifacts,
        repository=repository,
        queue=queue,
        verify_token=lambda token: token if token in {"alice", "bob"} else None,
    )


def test_async_submission_worker_consumption_and_completion() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle()
    app = _make_app(cfg, artifacts, repository, queue)
    secret = "private-async-source-canary"
    archive = _zip({"src/app.py": f"import hashlib\nhashlib.md5(b'{secret}')\n"})
    alice = {"Authorization": "Bearer alice"}

    with TestClient(app, base_url=_BASE_URL, headers=alice) as client:
        resp = client.post(
            "/api/v1/scans", files={"file": ("repo.zip", archive, "application/zip")}
        )
        assert resp.status_code == 202
        created = resp.json()
        assert created["state"] == "queued"
        scan_id = created["id"]
        assert resp.headers["Location"] == f"/api/v1/scans/{scan_id}"
        assert not list(app.state.jobs.directory.iterdir())
        assert app.state.jobs._reserved == 0

        # S3 holds only the private staged ZIP; SQS message contains minimal identifiers only.
        staged_key = source_object_key("alice", created["id"])
        assert staged_key in s3_client.objects
        assert len(sqs_client.queues[_PRIMARY_URL]) == 1
        raw_msg = sqs_client.queues[_PRIMARY_URL][0].body
        assert secret not in raw_msg
        assert "repo.zip" not in raw_msg
        parsed_msg = json.loads(raw_msg)
        assert set(parsed_msg) == {"schema_version", "scan_id", "user_id", "archive_sha256"}

        # Worker consumes with 20s long polling and completes scan durably.
        worker = ScanWorker(cfg, artifacts=artifacts, repository=repository, queue=queue)
        assert worker.run_once() == "completed"
        assert sqs_client.wait_times_seen == [20]
        assert not sqs_client.queues[_PRIMARY_URL]
        assert len(sqs_client.deleted_handles) == 1
        assert staged_key not in s3_client.objects
        assert object_key("alice", created["id"]) in s3_client.objects

        status = client.get(f"/api/v1/scans/{scan_id}")
        assert status.status_code == 200
        assert status.json()["state"] == "completed"
        assert set(status.json()["available_results"]) == {
            "findings",
            "assessment",
            "graph",
            "cbom",
        }
        findings = client.get(f"/api/v1/scans/{scan_id}/findings")
        assert findings.status_code == 200
        assert secret not in findings.text
        assert findings.json()["findings"][0]["algorithm"] == "MD5"


def test_duplicate_submissions_and_idempotency_conflict() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle()
    app = _make_app(cfg, artifacts, repository, queue)
    archive_a = _zip({"a.py": "import hashlib\nhashlib.md5(b'a')\n"})
    archive_b = _zip({"b.py": "import hashlib\nhashlib.sha1(b'b')\n"})
    alice = {"Authorization": "Bearer alice"}
    bob = {"Authorization": "Bearer bob"}

    with TestClient(app, base_url=_BASE_URL, headers=alice) as client:
        first = client.post(
            "/api/v1/scans",
            content=archive_a,
            headers={"Content-Type": "application/zip", "Idempotency-Key": "upload-key-1"},
        )
        second = client.post(
            "/api/v1/scans",
            content=archive_a,
            headers={"Content-Type": "application/zip", "Idempotency-Key": "upload-key-1"},
        )
        assert first.status_code == 202 and second.status_code == 202
        assert first.json()["id"] == second.json()["id"]
        assert len(sqs_client.queues[_PRIMARY_URL]) == 1

        # Same key with different payload is rejected with 409.
        conflict = client.post(
            "/api/v1/scans",
            content=archive_b,
            headers={"Content-Type": "application/zip", "Idempotency-Key": "upload-key-1"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "idempotency_conflict"

        # Another user can use the same idempotency key independently without collision.
        bob_submit = client.post(
            "/api/v1/scans",
            content=archive_b,
            headers={
                **bob,
                "Content-Type": "application/zip",
                "Idempotency-Key": "upload-key-1",
            },
        )
        assert bob_submit.status_code == 202
        assert bob_submit.json()["id"] != first.json()["id"]


def test_duplicate_messages_and_delayed_retry_protection() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle()
    app = _make_app(cfg, artifacts, repository, queue)
    archive = _zip({"app.py": "import hashlib\nhashlib.md5(b'dup')\n"})
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        scan_id = _submit(client, archive).json()["id"]

    # Simulate Standard SQS duplicate delivery while Worker 1 is still processing.
    worker1_entered = threading.Event()
    worker1_release = threading.Event()

    def slow_process(path: Path, settings: ApiSettings) -> JobOutcome:
        worker1_entered.set()
        assert worker1_release.wait(5)
        return process_archive(path, settings)

    body = sqs_client.queues[_PRIMARY_URL][0].body
    sqs_client.send_message(QueueUrl=_PRIMARY_URL, MessageBody=body)

    w1 = ScanWorker(
        cfg, artifacts=artifacts, repository=repository, queue=queue, process=slow_process
    )
    w2 = ScanWorker(cfg, artifacts=artifacts, repository=repository, queue=queue)

    t1 = threading.Thread(target=w1.run_once)
    t1.start()
    try:
        assert worker1_entered.wait(5)
        # Worker 2 picks up duplicate message while Worker 1 holds active lease.
        assert w2.run_once() == "busy_deferred"
        assert len(sqs_client.queues[_PRIMARY_URL]) == 2
    finally:
        worker1_release.set()
        t1.join(timeout=5)

    # After Worker 1 completed, a delayed duplicate message is deleted without overwriting.
    sqs_client.advance(cfg.sqs_visibility_timeout + 60)
    assert w2.run_once() == "already_terminal"
    assert not sqs_client.queues[_PRIMARY_URL]
    persisted = asyncio.run(repository.get_record("alice", scan_id))
    assert persisted is not None and persisted.status.state == JobState.COMPLETED


def test_visibility_timeout_extension_during_long_scan() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle(
        _settings(sqs_visibility_timeout=1, sqs_heartbeat_interval=0.1)
    )
    app = _make_app(cfg, artifacts, repository, queue)
    archive = _zip({"app.py": "import hashlib\nhashlib.md5(b'long')\n"})
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        scan_id = _submit(client, archive).json()["id"]

    def long_process(path: Path, settings: ApiSettings) -> JobOutcome:
        time.sleep(0.45)
        return process_archive(path, settings)

    worker = ScanWorker(
        cfg, artifacts=artifacts, repository=repository, queue=queue, process=long_process
    )
    assert worker.run_once() == "completed"
    # Heartbeat must have extended SQS visibility at least once before deletion.
    assert any(timeout == 1 for _, timeout in sqs_client.visibility_updates)
    record = asyncio.run(repository.get_record("alice", scan_id))
    assert record is not None and record.status.state == JobState.COMPLETED


def test_worker_crash_recovery_and_s3_dynamodb_reconciliation() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle(
        _settings(sqs_visibility_timeout=10)
    )
    app = _make_app(cfg, artifacts, repository, queue)
    archive = _zip({"app.py": "import hashlib\nhashlib.md5(b'crash')\n"})
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        scan_id = _submit(client, archive).json()["id"]

    # Scenario 1: Worker crashed mid-scan leaving an expired RUNNING lease in DynamoDB.
    asyncio.run(
        repository.claim_scan(
            "alice",
            scan_id,
            worker_id="dead-worker",
            lease_token="dead-token",
            lease_seconds=1,
            now=datetime.now(UTC) - timedelta(seconds=60),
        )
    )
    worker = ScanWorker(cfg, artifacts=artifacts, repository=repository, queue=queue)
    assert worker.run_once() == "completed"
    assert not sqs_client.queues[_PRIMARY_URL]

    # Scenario 2: Worker persisted reports.bin to S3, then crashed before DynamoDB terminal commit.
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        scan_id_2 = _submit(client, archive).json()["id"]
    running = asyncio.run(
        repository.claim_scan(
            "alice",
            scan_id_2,
            worker_id="dead-worker-2",
            lease_token="dead-token-2",
            lease_seconds=1,
            now=datetime.now(UTC) - timedelta(seconds=60),
        )
    ).record
    assert running is not None
    terminal = running.status.model_copy(
        update={
            "state": JobState.COMPLETED,
            "finished_at": datetime.now(UTC),
            "available_results": (Artifact.FINDINGS,),
        }
    )
    asyncio.run(artifacts.put("alice", terminal, {Artifact.FINDINGS: b'{"ok":true}'}))

    calls = []

    def fail_if_called(path: Path, settings: ApiSettings) -> JobOutcome:
        calls.append(path)
        return process_archive(path, settings)

    reconciler = ScanWorker(
        cfg, artifacts=artifacts, repository=repository, queue=queue, process=fail_if_called
    )
    assert reconciler.run_once() == "reconciled_from_s3"
    assert calls == []
    assert source_object_key("alice", scan_id_2) not in s3_client.objects
    final = asyncio.run(repository.get("alice", scan_id_2))
    assert final is not None and final.state == JobState.COMPLETED


def test_transient_retries_exponential_backoff_and_dlq_routing() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle(
        _settings(sqs_max_receives=3, sqs_backoff_base_seconds=10, sqs_backoff_max_seconds=100)
    )
    app = _make_app(cfg, artifacts, repository, queue)
    archive = _zip({"app.py": "import hashlib\nhashlib.md5(b'retry')\n"})

    # Verify exponential backoff progression helper
    b1 = backoff_seconds(1, base=10, maximum=100, jitter_fraction=0.0)
    b2 = backoff_seconds(2, base=10, maximum=100, jitter_fraction=0.0)
    b3 = backoff_seconds(5, base=10, maximum=100, jitter_fraction=0.0)
    assert (b1, b2, b3) == (10, 20, 100)

    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        scan_id = _submit(client, archive).json()["id"]

    attempts = 0

    def flaky_process(path: Path, settings: ApiSettings) -> JobOutcome:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RuntimeError("transient worker error")
        return process_archive(path, settings)

    worker = ScanWorker(
        cfg, artifacts=artifacts, repository=repository, queue=queue, process=flaky_process
    )
    assert worker.run_once() == "retry_scheduled"
    assert len(sqs_client.queues[_PRIMARY_URL]) == 1
    assert asyncio.run(repository.get("alice", scan_id)).state == JobState.QUEUED

    sqs_client.advance(25)
    assert worker.run_once() == "retry_scheduled"
    assert len(sqs_client.queues[_PRIMARY_URL]) == 1

    sqs_client.advance(40)
    assert worker.run_once() == "completed"
    assert not sqs_client.queues[_PRIMARY_URL]

    # Now exhaust all 3 receives and verify DLQ routing + terminal failure in DynamoDB.
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        dead_id = _submit(client, archive).json()["id"]

    def always_fail(path: Path, settings: ApiSettings) -> JobOutcome:
        raise RuntimeError("persistent crash canary")

    failing_worker = ScanWorker(
        cfg, artifacts=artifacts, repository=repository, queue=queue, process=always_fail
    )
    assert failing_worker.run_once() == "retry_scheduled"
    sqs_client.advance(25)
    assert failing_worker.run_once() == "retry_scheduled"
    sqs_client.advance(40)
    assert failing_worker.run_once() == "exhausted_to_dlq"
    assert not sqs_client.queues[_PRIMARY_URL]
    assert len(sqs_client.queues[_DLQ_URL]) == 1
    dead_status = asyncio.run(repository.get("alice", dead_id))
    assert dead_status is not None and dead_status.state == JobState.FAILED
    assert dead_status.diagnostics[0].code == "worker_retries_exhausted"
    assert "persistent crash canary" not in str(dead_status)

    # DLQ reconciler drains DLQ safely without altering already-terminal status.
    assert failing_worker.reconcile_dlq_once() == 1
    assert not sqs_client.queues[_DLQ_URL]


def test_poison_messages_and_dlq_reconciliation() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle(
        _settings(sqs_max_receives=3)
    )
    worker = ScanWorker(cfg, artifacts=artifacts, repository=repository, queue=queue)

    # Malformed JSON poison message routed to DLQ after max receives.
    sqs_client.send_message(QueueUrl=_PRIMARY_URL, MessageBody="{not-json")
    assert worker.run_once() == "poison_requeued"
    assert worker.run_once() == "poison_requeued"
    assert worker.run_once() == "poison_routed_dlq"
    assert not sqs_client.queues[_PRIMARY_URL]
    assert len(sqs_client.queues[_DLQ_URL]) == 1
    assert worker.reconcile_dlq_once() == 1
    assert not sqs_client.queues[_DLQ_URL]


def test_s3_persistence_failures_and_missing_source() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle()
    app = _make_app(cfg, artifacts, repository, queue)
    archive = _zip({"app.py": "import hashlib\nhashlib.md5(b's3')\n"})

    # Source staging S3 write failure returns 503 and releases idempotency key.
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        s3_client.failure = "write"
        rejected = client.post(
            "/api/v1/scans",
            content=archive,
            headers={"Content-Type": "application/zip", "Idempotency-Key": "retry-after-s3"},
        )
        assert rejected.status_code == 503
        assert not sqs_client.queues[_PRIMARY_URL]
        assert not db_client.items

        s3_client.failure = None
        accepted = client.post(
            "/api/v1/scans",
            content=archive,
            headers={"Content-Type": "application/zip", "Idempotency-Key": "retry-after-s3"},
        )
        assert accepted.status_code == 202
        scan_id = accepted.json()["id"]

    # Report S3 write failure during worker execution must NOT delete SQS message or mark completed.
    worker = ScanWorker(cfg, artifacts=artifacts, repository=repository, queue=queue)
    s3_client.failure = "write"
    assert worker.run_once() == "retry_scheduled"
    assert len(sqs_client.queues[_PRIMARY_URL]) == 1
    assert asyncio.run(repository.get("alice", scan_id)).state == JobState.QUEUED

    s3_client.failure = None
    sqs_client.advance(30)
    assert worker.run_once() == "completed"
    assert asyncio.run(repository.get("alice", scan_id)).state == JobState.COMPLETED

    # Missing source ZIP in S3 fails deterministically and deletes SQS message.
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        missing_id = _submit(client, archive).json()["id"]
    s3_client.delete_object(Key=source_object_key("alice", missing_id))
    assert worker.run_once() == "failed_missing_source"
    assert asyncio.run(repository.get("alice", missing_id)).state == JobState.FAILED


def test_cross_user_isolation_unauthorized_and_spoofed_sqs_payload() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle()
    app = _make_app(cfg, artifacts, repository, queue)
    archive = _zip({"app.py": "import hashlib\nhashlib.md5(b'iso')\n"})
    alice = {"Authorization": "Bearer alice"}
    bob = {"Authorization": "Bearer bob"}

    with TestClient(app, base_url=_BASE_URL) as client:
        unauth = client.post(
            "/api/v1/scans",
            content=archive,
            headers={"Content-Type": "application/zip"},
        )
        assert unauth.status_code == 401
        created = client.post(
            "/api/v1/scans",
            content=archive,
            headers={**alice, "Content-Type": "application/zip"},
        )
        assert created.status_code == 202
        scan_id = created.json()["id"]

        # Bob cannot view or delete Alice's queued or completed scan.
        assert client.get(f"/api/v1/scans/{scan_id}", headers=bob).status_code == 404
        assert client.delete(f"/api/v1/scans/{scan_id}", headers=bob).status_code == 404

        # Spoofed SQS message claiming bob owns Alice's scan_id is discarded safely.
        spoofed = ScanJobMessage(scan_id=scan_id, user_id="bob")
        sqs_client.send_message(QueueUrl=_PRIMARY_URL, MessageBody=spoofed.model_dump_json())

        worker = ScanWorker(cfg, artifacts=artifacts, repository=repository, queue=queue)
        assert worker.run_once() == "completed"
        assert worker.run_once() == "discarded_missing"
        assert client.get(f"/api/v1/scans/{scan_id}", headers=bob).status_code == 404
        assert client.get(f"/api/v1/scans/{scan_id}", headers=alice).json()["state"] == "completed"


def test_concurrent_workers_and_conditional_lease_safety() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle()
    app = _make_app(cfg, artifacts, repository, queue)
    archive = _zip({"app.py": "import hashlib\nhashlib.md5(b'concurrent')\n"})

    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        ids = [_submit(client, archive).json()["id"] for _ in range(4)]

    # Inject duplicate messages so workers contend on both same and distinct scans.
    for msg in list(sqs_client.queues[_PRIMARY_URL]):
        sqs_client.send_message(QueueUrl=_PRIMARY_URL, MessageBody=msg.body)

    processed: list[str] = []
    lock = threading.Lock()

    def tracking_process(path: Path, settings: ApiSettings) -> JobOutcome:
        with lock:
            processed.append(path.stem)
        time.sleep(0.05)
        return process_archive(path, settings)

    worker = ScanWorker(
        cfg, artifacts=artifacts, repository=repository, queue=queue, process=tracking_process
    )

    def drain():
        while not worker._stop.is_set():
            res = worker.run_once(wait_seconds=0)
            if res is None:
                return

    threads = [threading.Thread(target=drain) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    # Every scan must be processed cleanly at most once (while duplicates are deferred/terminal).
    assert sorted(processed) == sorted(ids)
    for scan_id in ids:
        assert asyncio.run(repository.get("alice", scan_id)).state == JobState.COMPLETED


def test_graceful_shutdown_finishes_or_releases_lease() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle(
        _settings(sqs_wait_seconds=0, worker_shutdown_grace_seconds=0.1)
    )
    app = _make_app(cfg, artifacts, repository, queue)
    archive = _zip({"app.py": "import hashlib\nhashlib.md5(b'shutdown')\n"})
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        scan_id = _submit(client, archive).json()["id"]

    entered = threading.Event()
    release = threading.Event()

    def blocked_process(path: Path, settings: ApiSettings) -> JobOutcome:
        entered.set()
        release.wait(2)
        return process_archive(path, settings)

    worker = ScanWorker(
        cfg, artifacts=artifacts, repository=repository, queue=queue, process=blocked_process
    )
    runner = threading.Thread(target=lambda: worker.run(concurrency=1))
    runner.start()
    try:
        assert entered.wait(5)
        worker.request_shutdown()
        runner.join(timeout=5)
        assert not runner.is_alive()
        # Because grace expired before scan finished, lease & SQS visibility were released!
        rec = asyncio.run(repository.get_record("alice", scan_id))
        assert rec is not None and rec.status.state == JobState.QUEUED
        assert rec.lease_token is None
    finally:
        release.set()

    # Restarted worker immediately picks up the released scan and completes it.
    recovered = ScanWorker(cfg, artifacts=artifacts, repository=repository, queue=queue)
    assert recovered.run_once(wait_seconds=0) == "completed"
    assert asyncio.run(repository.get("alice", scan_id)).state == JobState.COMPLETED


def test_enqueue_failure_and_stale_queued_reconciliation() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle(
        _settings(stale_scan_seconds=5)
    )
    app = _make_app(cfg, artifacts, repository, queue)
    archive = _zip({"app.py": "import hashlib\nhashlib.md5(b'enq')\n"})

    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        sqs_client.fail_send = True
        failed = client.post(
            "/api/v1/scans",
            content=archive,
            headers={"Content-Type": "application/zip", "Idempotency-Key": "enq-1"},
        )
        assert failed.status_code == 503
        assert failed.json()["error"]["code"] == "queue_unavailable"
        # Source ZIP cleaned up and idempotency key released so client can retry.
        assert not s3_client.objects

        sqs_client.fail_send = False
        ok = client.post(
            "/api/v1/scans",
            content=archive,
            headers={"Content-Type": "application/zip", "Idempotency-Key": "enq-1"},
        )
        assert ok.status_code == 202

        # Simulate API crash after S3+DDB creation before SQS publish (stale QUEUED).
        stale_id = uuid4()
        stale_zip = Path(app.state.jobs.directory) / "tmp.zip"
        stale_zip.write_bytes(archive)
        source_key, digest = asyncio.run(artifacts.put_source("alice", stale_id, stale_zip))
        stale_zip.unlink()
        stale_status = JobStatus(
            id=stale_id,
            state=JobState.QUEUED,
            created_at=datetime.now(UTC) - timedelta(seconds=60),
        )
        asyncio.run(
            repository.create_queued_scan(
                "alice", stale_status, source_key=source_key, archive_sha256=digest
            )
        )
        before_count = len(sqs_client.queues[_PRIMARY_URL])
        reconciled = asyncio.run(
            reconcile_scan(
                "alice",
                stale_id,
                repository=repository,
                artifacts=artifacts,
                queue=queue,
                stale_scan_seconds=5,
            )
        )
        assert reconciled is not None and reconciled.enqueued_at is not None
        assert len(sqs_client.queues[_PRIMARY_URL]) == before_count + 1


def test_worker_cli_refuses_when_disabled(monkeypatch) -> None:
    monkeypatch.setenv("QYPHRA_SCAN_WORKER_ENABLED", "false")
    assert worker_main([]) == 2


def test_env_configuration_and_cli_worker_parser(monkeypatch) -> None:
    monkeypatch.setenv("QYPHRA_API_SQS_ENABLED", "true")
    monkeypatch.setenv("SQS_SCAN_QUEUE_URL", _PRIMARY_URL)
    monkeypatch.setenv("SQS_SCAN_DLQ_URL", _DLQ_URL)
    monkeypatch.setenv("QYPHRA_SCAN_WORKER_ENABLED", "true")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    settings = ApiSettings.from_env()
    assert settings.sqs_enabled is True
    assert settings.sqs_queue_url == _PRIMARY_URL
    assert settings.sqs_dlq_url == _DLQ_URL
    assert settings.sqs_region == "us-east-1"
    assert settings.scan_worker_enabled is True

    parsed = build_parser().parse_args(["worker", "--concurrency", "3", "--once"])
    assert parsed.command == "worker"
    assert parsed.concurrency == 3
    assert parsed.once is True


def test_delayed_worker_cannot_overwrite_completed_scan_or_s3_reports() -> None:
    cfg, s3_client, db_client, sqs_client, artifacts, repository, queue = _bundle(
        _settings(sqs_visibility_timeout=1)
    )
    app = _make_app(cfg, artifacts, repository, queue)
    archive = _zip({"app.py": "import hashlib\nhashlib.md5(b'stale')\n"})
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer alice"}) as client:
        scan_id = _submit(client, archive).json()["id"]

    entered = threading.Event()
    release = threading.Event()

    def slow_fail_process(path: Path, settings: ApiSettings) -> JobOutcome:
        entered.set()
        assert release.wait(5)
        return JobOutcome({Artifact.FINDINGS: b'{"tampered":false}'})

    w1 = ScanWorker(
        cfg, artifacts=artifacts, repository=repository, queue=queue, process=slow_fail_process
    )
    w2 = ScanWorker(cfg, artifacts=artifacts, repository=repository, queue=queue)

    t1 = threading.Thread(target=w1.run_once)
    t1.start()
    try:
        assert entered.wait(5)
        # Simulate visibility + lease expiry before Worker 1 finishes.
        sqs_client.advance(10)
        key = ("alice", scan_id)
        db_client.items[key]["lease_expires_at"] = {"N": str(int(time.time()) - 10)}
        assert w2.run_once() == "completed"
        winner_reports = s3_client.objects[object_key("alice", scan_id)]
    finally:
        release.set()
        t1.join(timeout=5)

    # Worker 1 must detect lease loss and NOT overwrite S3 reports or DynamoDB status.
    assert s3_client.objects[object_key("alice", scan_id)] == winner_reports
    final = asyncio.run(repository.get("alice", scan_id))
    assert final is not None and final.state == JobState.COMPLETED

    # Conditional transitions explicitly reject stale direct complete_scan writes too.
    with pytest.raises(ScanStateConflict):
        asyncio.run(repository.save("alice", final.model_copy(update={"state": JobState.RUNNING})))
    assert not asyncio.run(
        repository.complete_scan(
            "alice",
            final.model_copy(update={"state": JobState.FAILED}),
            lease_token="stale-token",
        )
    )

