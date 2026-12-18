from __future__ import annotations

import asyncio
import io
import threading
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import boto3
import pytest
from botocore.awsrequest import AWSResponse
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from test_api import _BASE_URL, _poll, _submit, _zip
from test_api_artifacts import MockS3

from ecdat.api import create_app
from ecdat.api_artifacts import S3Artifacts
from ecdat.api_engine import process_archive
from ecdat.api_models import TERMINAL_STATES, ApiSettings, JobState, JobStatus
from ecdat.api_scan_repository import DynamoScanRepository, ScanStateConflict


class MockDynamo:
    def __init__(self):
        self.items = {}
        self.lock = threading.Lock()
        self.fail = None

    @staticmethod
    def key(row):
        return row["user_id"]["S"], row["scan_id"]["S"]

    @staticmethod
    def conflict(operation):
        raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, operation)

    def put_item(self, *, Item, ConditionExpression, ExpressionAttributeValues, **kwargs):
        if self.fail == "write":
            raise RuntimeError("private provider information")
        key = self.key(Item)
        with self.lock:
            current = self.items.get(key, {})
            values = ExpressionAttributeValues
            if "deleting" in current:
                self.conflict("PutItem")
            allowed = (
                current.get("status") == values[":same"]
                or (not current and "attribute_not_exists(scan_id)" in ConditionExpression)
                or (":previous" in values and current.get("state") == values[":previous"])
                or (":queued" in values and current.get("state") == values[":queued"])
            )
            if not allowed:
                self.conflict("PutItem")
            self.items[key] = Item
        return {}

    def get_item(self, *, Key, ConsistentRead, **kwargs):
        assert ConsistentRead
        if self.fail == "read":
            raise RuntimeError("private provider information")
        item = self.items.get(self.key(Key))
        return {"Item": item} if item else {}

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
        assert "expires_at" in FilterExpression and "deleting" in FilterExpression
        owner = ExpressionAttributeValues[":owner"]["S"]
        now = int(ExpressionAttributeValues[":now"]["N"])
        cursor = self.key(ExclusiveStartKey)[1] if ExclusiveStartKey else None
        rows = sorted(
            (key for key in self.items if key[0] == owner and (not cursor or key[1] < cursor)),
            reverse=True,
        )
        result = {
            "Items": [
                row
                for key in rows[:Limit]
                if "deleting" not in (row := self.items[key])
                and ("expires_at" not in row or int(row["expires_at"]["N"]) > now)
            ],
        }
        if len(rows) > Limit:
            result["LastEvaluatedKey"] = {
                "user_id": {"S": owner},
                "scan_id": {"S": rows[Limit - 1][1]},
            }
        return result

    def update_item(self, *, Key, ConditionExpression, UpdateExpression, **kwargs):
        assert "#state IN" in ConditionExpression and "REMOVE expires_at" in UpdateExpression
        row = self.items.get(self.key(Key))
        if row is None or row["state"]["S"] not in TERMINAL_STATES:
            self.conflict("UpdateItem")
        row["deleting"] = {"BOOL": True}
        row.pop("expires_at", None)
        return {}

    def delete_item(self, *, Key, **kwargs):
        if self.fail == "delete":
            raise RuntimeError("private provider information")
        row = self.items.get(self.key(Key))
        if row and "deleting" not in row:
            self.conflict("DeleteItem")
        self.items.pop(self.key(Key), None)
        return {}


def test_persistent_lifecycle_history_isolation_and_deletion():
    db, s3 = MockDynamo(), MockS3()
    config = ApiSettings(s3_bucket="fixture-bucket", dynamodb_retention_days=7)
    started, release = threading.Event(), threading.Event()
    alice = {"Authorization": "Bearer alice"}
    bob = {"Authorization": "Bearer bob"}

    def process(path, settings):
        started.set()
        assert release.wait(5)
        return process_archive(path, settings)

    def app():
        return create_app(
            config,
            artifacts=S3Artifacts(config, client=s3),
            repository=DynamoScanRepository(config, client=db),
            verify_token=lambda token: token if token in {"alice", "bob"} else None,
            processor=process,
        )

    with TestClient(app(), base_url=_BASE_URL, headers=alice) as client:
        url = _submit(
            client, _zip({"main.py": "import hashlib\nhashlib.md5(b'fixture')\n"})
        ).headers["location"]
        try:
            assert started.wait(5)
            active = client.get(url).json()
            assert active["state"] == "running"
            item = db.items["alice", active["id"]]
            assert "expires_at" not in item
            assert client.delete(url).status_code == 409
        finally:
            release.set()
        complete = _poll(client, url)
        assert complete["state"] == "completed"
        item = db.items["alice", complete["id"]]
        assert item["report_key"]["S"] in s3.objects
        assert item["config"]["M"]["ingestion"]["M"]["max_files"]["N"] == str(config.max_files)
        finished = datetime.fromisoformat(complete["finished_at"])
        assert int(item["expires_at"]["N"]) == int((finished + timedelta(days=7)).timestamp())
        assert "fixture" not in item["status"]["S"]

    with TestClient(app(), base_url=_BASE_URL) as client:
        assert client.get("/api/v1/scans").status_code == 401
        assert client.delete(url).status_code == 401
        assert client.get("/api/v1/scans", headers=bob).json()["scans"] == []
        for method in (client.get, client.delete):
            assert method(url, headers=bob).status_code == 404
        assert client.get(f"{url}/cbom", headers=bob).status_code == 404
        assert client.get(url, headers=alice).json() == complete
        assert client.get("/api/v1/scans", headers=alice).json()["scans"] == [complete]
        assert client.get(f"{url}/cbom", headers=alice).json()["bomFormat"] == "CycloneDX"
        db.fail = "read"
        assert client.get(url, headers=alice).json()["error"]["code"] == "scan_metadata_unavailable"
        db.fail = None
        s3.failure = "delete"
        assert client.delete(url, headers=alice).status_code == 503
        assert "expires_at" not in item and "deleting" in item and s3.objects
        assert client.get(url, headers=alice).status_code == 404
        s3.failure = None
        db.fail = "delete"
        assert client.delete(url, headers=alice).status_code == 503
        assert not s3.objects and db.items
        db.fail = None
        assert client.delete(url, headers=alice).status_code == 204
        assert not db.items


def test_conditional_transitions_retention_and_query_pages():
    db = MockDynamo()
    now = datetime.now(UTC)

    async def run():
        repository = DynamoScanRepository(ApiSettings(), client=db)
        queued = JobStatus(id=uuid4(), state=JobState.QUEUED, created_at=now)
        await repository.save("alice", queued)
        assert "expires_at" not in db.items["alice", str(queued.id)]
        running = queued.model_copy(update={"state": JobState.RUNNING, "started_at": now})
        await repository.save("alice", running)
        complete = running.model_copy(update={"state": JobState.COMPLETED, "finished_at": now})
        failed = complete.model_copy(update={"state": JobState.FAILED})
        results = await asyncio.gather(
            repository.save("alice", complete),
            repository.save("alice", failed),
            return_exceptions=True,
        )
        assert results.count(None) == 1
        assert sum(isinstance(result, ScanStateConflict) for result in results) == 1
        winner = await repository.get("alice", queued.id)
        assert winner == (complete if results[0] is None else failed)
        await repository.save("alice", winner)
        with pytest.raises(ScanStateConflict):
            await repository.save("alice", running)
        assert "expires_at" not in db.items["alice", str(queued.id)]
        another = queued.model_copy(update={"id": uuid4()})
        await repository.save("alice", another)
        await repository.save("bob", another)
        page = await repository.history("alice", None, 1)
        assert page.next_cursor and len(page.scans) == 1
        next_page = await repository.history("alice", page.next_cursor, 1)
        assert {page.scans[0].id, next_page.scans[0].id} == {queued.id, another.id}

        expiring = DynamoScanRepository(ApiSettings(dynamodb_retention_days=1), client=db)
        expired = queued.model_copy(update={"id": uuid4(), "created_at": now - timedelta(days=3)})
        await expiring.save("alice", expired)
        await expiring.save(
            "alice",
            expired.model_copy(
                update={
                    "state": JobState.FAILED,
                    "finished_at": now - timedelta(days=2),
                }
            ),
        )
        assert await expiring.get("alice", expired.id) is None
        assert await expiring.get("alice", expired.id, for_deletion=True) is not None
        assert expired.id not in {
            item.id for item in (await expiring.history("alice", None, 25)).scans
        }

    asyncio.run(run())


def test_dynamodb_outage_releases_staged_upload():
    db, s3 = MockDynamo(), MockS3()
    config = ApiSettings(s3_bucket="fixture-bucket", workers=1, queued_jobs=0)
    app = create_app(
        config,
        artifacts=S3Artifacts(config, client=s3),
        repository=DynamoScanRepository(config, client=db),
        verify_token=lambda _: "alice",
    )
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer fixture"}) as client:
        db.fail = "write"
        response = _submit(client, _zip({"main.py": "pass"}))
        assert response.status_code == 503 and response.headers["Retry-After"] == "1"
        assert "private provider information" not in response.text
        assert not list(app.state.jobs.directory.iterdir())
        db.fail = None
        assert _submit(client, _zip({"main.py": "pass"})).status_code == 202


def test_sdk_retries_throttled_dynamodb_requests(monkeypatch):
    class Raw(io.BytesIO):
        def stream(self, **kwargs):
            yield self.read()

    calls = []

    def send(request, **kwargs):
        calls.append(request)
        if len(calls) == 1:
            return AWSResponse(
                request.url,
                400,
                {},
                Raw(b'{"__type":"ProvisionedThroughputExceededException"}'),
            )
        return AWSResponse(request.url, 200, {}, Raw(b'{"Items":[]}'))

    factory = boto3.client

    def mock_client(*args, **kwargs):
        client = factory(
            *args, **kwargs, aws_access_key_id="testing", aws_secret_access_key="testing"
        )
        monkeypatch.setattr(client._endpoint.http_session, "send", send)
        return client

    monkeypatch.setattr(boto3, "client", mock_client)
    client = DynamoScanRepository(ApiSettings(dynamodb_attempts=2))
    assert asyncio.run(client.history("alice", None, 25)).scans == ()
    assert len(calls) == 2
