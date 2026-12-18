import io
from uuid import uuid4

import boto3
from botocore.awsrequest import AWSResponse
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from test_api import _BASE_URL, _poll, _submit, _zip

from ecdat.api import create_app
from ecdat.api_artifacts import S3Artifacts, object_key
from ecdat.api_models import ApiSettings


class MockS3:
    def __init__(self):
        self.objects = {}
        self.failure = None

    def put_object(self, *, Key, Body, ServerSideEncryption, **kwargs):
        if self.failure == "write":
            raise RuntimeError("private provider diagnostic")
        assert ServerSideEncryption == "AES256"
        self.objects[Key] = Body

    def get_object(self, *, Key, Range, **kwargs):
        if self.failure == "read":
            raise RuntimeError("private provider diagnostic")
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
        first, last = map(int, Range.removeprefix("bytes=").split("-"))
        return {"Body": io.BytesIO(self.objects[Key][first : last + 1]), "ETag": '"fixture"'}

    def list_objects_v2(self, *, Prefix, MaxKeys, **kwargs):
        assert MaxKeys == 1
        return {"Contents": [key for key in self.objects if key == Prefix]}

    def delete_object(self, *, Key, **kwargs):
        if self.failure == "delete":
            raise RuntimeError("private provider diagnostic")
        self.objects.pop(Key, None)


def test_durable_artifacts_ownership_redaction_and_cleanup():
    mock = MockS3()
    config = ApiSettings(s3_bucket="fixture-bucket")
    app = create_app(
        config,
        artifacts=S3Artifacts(config, client=mock),
        verify_token=lambda token: token if token in {"alice", "bob"} else None,
    )
    alice = {"Authorization": "Bearer alice"}
    bob = {"Authorization": "Bearer bob"}
    source = "import hashlib\nhashlib.md5(b'private-canary-secret')\n"
    with TestClient(app, base_url=_BASE_URL, headers=alice) as client:
        url = _submit(client, _zip({"app.py": source})).headers["location"]
        status = _poll(client, url)
        assert status["state"] == "completed"
        assert len(mock.objects) == 1
        key, data = next(iter(mock.objects.items()))
        assert key.startswith("users/2bd806c97f0e00af")
        assert key.endswith(f"/scans/{status['id']}/reports.bin")
        assert b"private-canary-secret" not in data
        assert not list(app.state.jobs.directory.iterdir())

    with TestClient(app, base_url=_BASE_URL) as client:
        for route in (url, f"{url}/cbom", f"{url}/findings"):
            assert client.get(route).status_code == 401
            assert client.get(route, headers=bob).status_code == 404
            assert client.get(route, headers=alice).status_code == 200
        assert client.delete(url).status_code == 401
        assert client.delete(url, headers=bob).status_code == 404
        assert client.get(f"{url}/cbom", headers=alice).json()["bomFormat"] == "CycloneDX"
        mock.failure = "read"
        response = client.get(url, headers=alice)
        assert response.status_code == 503
        assert "private provider diagnostic" not in response.text
        mock.failure = "delete"
        assert client.delete(url, headers=alice).status_code == 503
        assert key in mock.objects
        mock.failure = None
        assert client.delete(url, headers=alice).status_code == 204
        assert client.get(url, headers=alice).status_code == 404
        assert not mock.objects


def test_failed_upload_releases_worker_and_reports_failure():
    mock = MockS3()
    mock.failure = "write"
    config = ApiSettings(s3_bucket="fixture-bucket", workers=1, queued_jobs=0)
    app = create_app(
        config, artifacts=S3Artifacts(config, client=mock), verify_token=lambda _: "owner"
    )
    with TestClient(app, base_url=_BASE_URL, headers={"Authorization": "Bearer fixture"}) as client:
        data = _zip({"app.py": "import hashlib\nhashlib.md5(b'fixture')\n"})
        url = _submit(client, data).headers["location"]
        status = _poll(client, url)
        assert status["state"] == "failed"
        assert status["diagnostics"][-1]["code"] == "artifact_storage_failed"
        assert not list(app.state.jobs.directory.iterdir())
        mock.failure = None
        assert _poll(client, _submit(client, data).headers["location"])["state"] == "completed"


def test_sdk_retries_transient_service_failure(monkeypatch):
    class Raw(io.BytesIO):
        def stream(self, **kwargs):
            yield self.read()

    attempts = []

    def send(request, **kwargs):
        attempts.append(request)
        if len(attempts) == 1:
            return AWSResponse(request.url, 503, {}, Raw(b"<Error><Code>SlowDown</Code></Error>"))
        return AWSResponse(request.url, 204, {}, Raw())

    client = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
        config=Config(retries={"mode": "standard", "total_max_attempts": 2}),
    )
    monkeypatch.setattr(client._endpoint.http_session, "send", send)
    from anyio import run

    job_id = uuid4()
    store = S3Artifacts(ApiSettings(s3_bucket="fixture-bucket"), client=client)

    async def delete():
        await store.delete("../owner", job_id)

    run(delete)
    assert len(attempts) == 2
    assert f"/{object_key('../owner', job_id)}" in attempts[-1].url
    assert ".." not in attempts[-1].url
