import asyncio
import io
import stat
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import ValidationError
from starlette.types import Message, Scope

from ecdat.api import create_app
from ecdat.api_engine import JobOutcome, process_archive
from ecdat.api_jobs import MemoryJobStore
from ecdat.api_models import ApiSettings, Artifact
from ecdat.scanner import scan_path

_SCANS = "/api/v1/scans"
_BASE_URL = "http://127.0.0.1:8000"
_SOURCE = "import hashlib\nhashlib.md5(b'fixture')\n"


def _zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()


def _client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url=_BASE_URL)


def _submit(client: TestClient, data: bytes, *, filename: str = "project.zip") -> Response:
    return client.post(_SCANS, files={"file": (filename, data, "application/zip")})


def _poll(client: TestClient, url: str, states: set[str] | None = None) -> dict:
    expected = states or {"completed", "partial", "failed"}
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = client.get(url)
        assert response.status_code == 200
        job = response.json()
        if job["state"] in expected:
            return job
        time.sleep(0.01)
    pytest.fail(f"Job did not reach {expected}: {job}")


def test_health_openapi_and_local_browser_guards() -> None:
    with _client(create_app()) as client:
        assert client.get("/api/v1/health").json() == {
            "status": "ok",
            "service": "qyphra",
            "api_version": "v1",
        }
        schema = client.get("/openapi.json").json()
        assert schema["info"]["title"] == "Qyphra local API"
        scan_paths = {"", "/findings", "/assessment", "/graph", "/cbom"}
        assert {_SCANS + "/{id}" + suffix for suffix in scan_paths} <= set(schema["paths"])
        request = schema["paths"][_SCANS]["post"]["requestBody"]["content"]
        assert request["multipart/form-data"]["schema"]["properties"]["file"]["format"] == "binary"
        assert "application/zip" in request

        for origin in ("http://localhost:5173", "http://localhost:6001", "http://127.0.0.1:6001"):
            preflight = client.options(
                _SCANS,
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type",
                },
            )
            assert preflight.status_code == 200
            assert preflight.headers["access-control-allow-origin"] == origin
        invalid_preflight = client.options(
            _SCANS,
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "DELETE",
            },
        )
        assert invalid_preflight.status_code == 400
        assert invalid_preflight.json()["error"]["code"] == "invalid_preflight"
        denied = client.post(
            _SCANS,
            content=b"not read",
            headers={"Origin": "https://example.invalid", "Content-Type": "application/zip"},
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "origin_denied"
        assert not list(client.app.state.jobs.directory.iterdir())
        rebinding = client.get("/api/v1/health", headers={"Host": "qyphra.example.invalid"})
        assert rebinding.status_code == 400
        assert rebinding.json()["error"]["code"] == "invalid_host"
        assert client.get("/api/v1/health", headers={"Host": "[::1]:8000"}).status_code == 200
    with pytest.raises(ValidationError):
        ApiSettings(cors_origins=("https://remote.example",))


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
def test_configured_upload_origin_accepts_both_local_aliases(monkeypatch, host: str) -> None:
    monkeypatch.setenv("QYPHRA_API_CORS_ORIGINS", f"http://{host}:6001")
    monkeypatch.setenv("QYPHRA_API_MAX_UPLOAD_BYTES", "128")
    monkeypatch.setenv("QYPHRA_API_MAX_EXPANDED_BYTES", "8192")
    monkeypatch.setenv("QYPHRA_API_MAX_FILE_BYTES", "2048")
    monkeypatch.setenv("QYPHRA_API_MAX_FILES", "4")
    with _client(create_app(ApiSettings.from_env())) as client:
        for alias in ("localhost", "127.0.0.1"):
            origin = f"http://{alias}:6001"
            limits = client.get("/api/v1/upload-limits", headers={"Origin": origin})
            assert limits.headers["access-control-allow-origin"] == origin
            assert (
                limits.json().items()
                >= {
                    "max_upload_bytes": 128,
                    "max_expanded_bytes": 8192,
                    "max_file_bytes": 2048,
                    "max_files": 4,
                }.items()
            )
            rejected = client.post(
                _SCANS,
                content=b"x" * (80 * 1024),
                headers={"Origin": origin, "Content-Type": "application/zip"},
            )
            assert rejected.status_code == 413
            assert rejected.headers["access-control-allow-origin"] == origin
            assert rejected.json()["error"]["code"] == "upload_too_large"
        for origin in (
            "http://localhost:6002",
            "https://localhost:6001",
            "http://localhost.evil:6001",
            "null",
        ):
            denied = client.post(_SCANS, headers={"Origin": origin})
            assert denied.status_code == 403
            assert "access-control-allow-origin" not in denied.headers
        assert not list(client.app.state.jobs.directory.iterdir())


def test_large_zip_upload_and_cleanup(tmp_path: Path) -> None:
    archive = tmp_path / "large.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("src/app.py", _SOURCE)
        for name in range(7):
            with output.open(f"data/{name}.bin", "w") as member:
                for _ in range(10):
                    member.write(bytes(1024 * 1024))
        for name in range(2500):
            output.writestr(f"data/placeholders/{name}.txt", "")

    def chunks() -> Iterator[bytes]:
        with archive.open("rb") as source:
            while chunk := source.read(64 * 1024):
                yield chunk

    with _client(create_app()) as client:
        assert client.get("/api/v1/upload-limits").json()["max_upload_bytes"] == 100 * 1024 * 1024
        upload = client.post(_SCANS, content=chunks(), headers={"Content-Type": "application/zip"})
        assert upload.status_code == 202
        job = _poll(client, upload.headers["location"])
        assert job["state"] == "completed"
        assert (
            client.get(f"{upload.headers['location']}/findings").json()["findings"][0]["file"]
            == "src/app.py"
        )
        assert not list(client.app.state.jobs.directory.iterdir())


@pytest.mark.parametrize("multipart", [True, False])
def test_upload_results_link_to_engine_refs_and_omit_source(
    tmp_path: Path, multipart: bool
) -> None:
    source = "import hashlib\nhashlib.md5(b'private-source-canary')\n"
    archive = _zip(
        {
            "src/crypto.py": source,
            "private.pem": (
                "-----BEGIN PRIVATE KEY-----\nprivate-pem-canary\n-----END PRIVATE KEY-----\n"
            ),
            "pyproject.toml": (
                '[project]\ndependencies = ["cryptography @ https://secret-dependency-canary/'
                'package.whl"]\n'
            ),
        }
    )
    expected = tmp_path / "compatible.zip"
    expected.write_bytes(archive)
    finding = scan_path(expected).findings[0]
    app = create_app()
    with _client(app) as client:
        result = (
            _submit(client, archive, filename="../../unsafe-upload-name.zip")
            if multipart
            else client.post(_SCANS, content=archive, headers={"Content-Type": "application/zip"})
        )
        assert result.status_code == 202
        created = result.json()
        assert created["state"] == "queued"
        assert created["started_at"] is None and created["available_results"] == []
        url = result.headers["location"]
        assert url == f"{_SCANS}/{created['id']}"
        job = _poll(client, url)
        assert job["state"] == "completed" and not job["diagnostics"]
        assert set(job["available_results"]) == {"findings", "assessment", "graph", "cbom"}
        assert job["started_at"] and job["finished_at"]
        assert not list(app.state.jobs.directory.iterdir())

        responses = {
            artifact: client.get(f"{url}/{artifact}") for artifact in job["available_results"]
        }
        for response in responses.values():
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["x-content-type-options"] == "nosniff"
            assert "unsafe-upload-name" not in response.text
            assert "private-source-canary" not in response.text
            assert "private-pem-canary" not in response.text
            assert "secret-dependency-canary" not in response.text
            assert "qyphra-api-" not in response.text
        data = {artifact: response.json() for artifact, response in responses.items()}
        ref = f"occurrence/{finding.finding_id}"
        assert data["findings"]["root"] == "."
        assert data["findings"]["findings"][0]["finding_id"] == finding.finding_id
        assert data["findings"]["findings"][0]["file"] == "src/crypto.py"
        assert data["assessment"]["assessments"][0]["evidence"]["occurrence_ref"] == ref
        plan = data["graph"]["migration_plan"]
        assert len(plan["candidates"]) == 1 and not plan["monitor"]
        candidate = plan["candidates"][0]
        assert candidate["evidence"]["occurrence_ref"] == ref
        assert candidate["priority"]["level"] == "immediate"
        origin = next(
            edge for edge in data["graph"]["edges"] if edge["id"] == candidate["assessment_edge_id"]
        )
        assert origin["data"]["evidence"] == candidate["evidence"]
        assert ref in {
            node["data"]["occurrence_ref"]
            for node in data["graph"]["nodes"]
            if node["type"] == "risk_assessment"
        }
        assert ref in {
            item["bom-ref"]
            for component in data["cbom"]["components"]
            for item in component.get("evidence", {}).get("occurrences", ())
        }


@pytest.mark.parametrize(
    "payload",
    [
        b"not a zip",
        _zip({"../escape.py": _SOURCE}),
        _zip({"C:/absolute.py": _SOURCE}),
        _zip({".. /alternate-traversal.py": _SOURCE}),
        _zip({"node_modules/../../escape.py": _SOURCE}),
        _zip({"too-big.py": "a" * (2 * 1024 * 1024 + 1)}),
        _zip({".git/bomb.bin": "a" * (1024 * 1024)}),
    ],
)
def test_invalid_archive_fails_without_exception_disclosure(payload: bytes) -> None:
    with _client(create_app()) as client:
        accepted = _submit(client, payload)
        assert accepted.status_code == 202
        url = accepted.headers["location"]
        job = _poll(client, url)
        assert job["state"] == "failed"
        assert job["available_results"] == []
        assert job["diagnostics"][0]["code"] == "invalid_archive"
        sensitive = (
            "escape.py",
            "absolute.py",
            "alternate-traversal.py",
            "too-big.py",
            "Traceback",
        )
        for value in sensitive:
            assert value not in str(job)
        result = client.get(f"{url}/findings")
        assert result.status_code == 409
        assert result.json()["error"]["code"] == "result_unavailable"
        assert not list(client.app.state.jobs.directory.iterdir())


@pytest.mark.parametrize("name", ["link.py", "node_modules/link.py"])
def test_zip_symlink_rejected(name: str) -> None:
    contents = io.BytesIO()
    entry = zipfile.ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(contents, "w") as archive:
        archive.writestr(entry, "/outside/secret")
    with _client(create_app()) as client:
        job = _poll(client, _submit(client, contents.getvalue()).headers["location"])
        assert job["state"] == "failed"
        assert job["diagnostics"][0]["code"] == "invalid_archive"
        assert "/outside" not in str(job)


def test_expansion_and_file_limits_and_ignored_directories() -> None:
    archive = {
        "src/app.py": _SOURCE,
        ".git/objects/large.txt": "ignored" * 40,
        "node_modules/pkg/app.py": _SOURCE,
        ".venv/app.py": _SOURCE,
        ".next/cache/app.py": _SOURCE,
    }
    settings = ApiSettings(max_files=1, max_file_bytes=48, max_expanded_bytes=48)
    with _client(create_app(settings)) as client:
        job = _poll(client, _submit(client, _zip(archive)).headers["location"])
        assert job["state"] == "completed"
        for extra in ({"second.py": "pass"}, {"src/app.py": "x" * 49}):
            job = _poll(client, _submit(client, _zip(archive | extra)).headers["location"])
            assert job["diagnostics"][0]["code"] == "archive_limit"
        assert not list(client.app.state.jobs.directory.iterdir())
    with _client(create_app(settings.model_copy(update={"max_files": 2}))) as client:
        job = _poll(
            client, _submit(client, _zip(archive | {"more.txt": "x" * 48})).headers["location"]
        )
        assert job["diagnostics"][0]["code"] == "archive_limit"


def test_member_limit_counts_ignored_entries_and_checks_directory_counts() -> None:
    contents = _zip({"app.py": _SOURCE, ".git/one": "x", ".git/two": "y"})
    forged = bytearray(contents)
    forged[-14:-10] = b"\x01\x00\x01\x00"
    with _client(create_app(ApiSettings(max_archive_members=2))) as client:
        for archive in (contents, bytes(forged)):
            job = _poll(client, _submit(client, archive).headers["location"])
            assert job["diagnostics"][0]["code"] == "archive_limit"
        assert not list(client.app.state.jobs.directory.iterdir())


def test_ignored_local_headers_are_validated_and_zip64_is_accepted(monkeypatch) -> None:
    malformed = _zip({".git/bad": "data", "src.py": _SOURCE}).replace(b".git/bad", b".git/lie", 1)
    with monkeypatch.context() as patch:
        patch.setattr(zipfile, "ZIP64_LIMIT", 32)
        zip64 = _zip({"src.py": _SOURCE})
    with _client(create_app()) as client:
        bad_job = _poll(client, _submit(client, malformed).headers["location"])
        assert bad_job["diagnostics"][0]["code"] == "invalid_archive"
        good_job = _poll(client, _submit(client, zip64).headers["location"])
        assert good_job["state"] == "completed"


@pytest.mark.parametrize(("disconnect", "status"), [(True, 400), (False, 408)])
def test_interrupted_stream_removes_staging_file_and_releases_slot(
    disconnect: bool, status: int
) -> None:
    app = create_app(ApiSettings(upload_timeout_seconds=0.5, workers=1, queued_jobs=0))
    prefix = b"x" * (16 * 1024)
    with _client(app) as client:
        messages: list[Message] = []
        first = True

        async def receive() -> Message:
            nonlocal first
            if first:
                first = False
                return {"type": "http.request", "body": prefix, "more_body": True}
            staged = list(app.state.jobs.directory.glob("*.zip"))
            assert len(staged) == 1
            assert staged[0].read_bytes() == prefix
            if not disconnect:
                await asyncio.sleep(10)
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            messages.append(message)

        scope: Scope = {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": _SCANS,
            "query_string": b"",
            "headers": [(b"host", b"localhost:8000"), (b"content-type", b"application/zip")],
        }
        assert client.portal is not None
        client.portal.call(app, scope, receive, send)
        assert messages[0]["status"] == status
        assert not list(app.state.jobs.directory.iterdir())
        assert _submit(client, _zip({"app.py": _SOURCE})).status_code == 202


def test_size_limits_apply_to_raw_multipart_and_streaming_requests() -> None:
    with _client(create_app(ApiSettings(max_upload_bytes=128))) as client:
        raw = client.post(_SCANS, content=b"x" * 129, headers={"Content-Type": "application/zip"})
        multipart = _submit(client, b"x" * 129)
        streamed = client.post(
            _SCANS,
            content=iter([b"x" * 64, b"x" * 65]),
            headers={"Content-Type": "application/zip"},
        )

        def multipart_stream() -> Iterator[bytes]:
            yield b'--test\r\nContent-Disposition: form-data; name="file"; filename="x.zip"\r\n\r\n'
            yield b"x" * (64 * 1024 + 512)
            yield b"\r\n--test--\r\n"

        streamed_multipart = client.post(
            _SCANS,
            content=multipart_stream(),
            headers={"Content-Type": "multipart/form-data; boundary=test"},
        )
        for rejected in (raw, multipart, streamed, streamed_multipart):
            assert rejected.status_code == 413
            assert rejected.json()["error"]["code"] == "upload_too_large"
        assert not list(client.app.state.jobs.directory.iterdir())
        assert _submit(client, _zip({})).status_code == 202


def test_bad_requests_use_safe_error_envelope() -> None:
    with _client(create_app()) as client:
        with_wrong_field = client.post(_SCANS, files={"other": ("x.zip", b"data")})
        malformed_multipart = client.post(
            _SCANS, content=b"not multipart", headers={"Content-Type": "multipart/form-data"}
        )
        truncated_multipart = client.post(
            _SCANS,
            content=(
                b'--test\r\nContent-Disposition: form-data; name="file"; filename="x.zip"'
                b"\r\n\r\nabc"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=test"},
        )
        blank = client.post(_SCANS, content=b"", headers={"Content-Type": "application/zip"})
        unsupported = client.post(_SCANS, json={"path": "/arbitrary/path"})
        bad_id = client.get(f"{_SCANS}/unknown/path")
        invalid_uuid = client.get(f"{_SCANS}/private-uuid-canary")
        unknown = client.get(f"{_SCANS}/{uuid4()}")
        for response, status, error in (
            (with_wrong_field, 422, "invalid_upload"),
            (malformed_multipart, 400, "invalid_request"),
            (truncated_multipart, 400, "invalid_request"),
            (blank, 400, "empty_upload"),
            (unsupported, 415, "unsupported_media_type"),
            (bad_id, 404, "not_found"),
            (invalid_uuid, 422, "invalid_request"),
            (unknown, 404, "scan_not_found"),
        ):
            assert response.status_code == status
            assert set(response.json()) == {"error"}
            assert response.json()["error"]["code"] == error
            assert "canary" not in response.text


def test_partial_input_and_component_results_are_retained() -> None:
    data = _zip(
        {
            "app.py": _SOURCE,
            "broken.py": "secret-exception-canary@",
            "package.json": '{"dependencies": null}',
        }
    )
    with _client(create_app()) as client:
        url = _submit(client, data).headers["location"]
        job = _poll(client, url)
        assert job["state"] == "partial"
        assert {item["code"] for item in job["diagnostics"]} == {
            "input_diagnostics",
            "component_failed",
        }
        assert set(job["available_results"]) == {"findings", "assessment", "graph"}
        findings = client.get(f"{url}/findings")
        assert findings.json()["summary"]["findings"] == 1
        assert findings.json()["errors"] == [
            "broken.py: SyntaxError while reading or parsing graph input"
        ]
        assert "secret-exception-canary" not in findings.text
        cbom = client.get(f"{url}/cbom")
        assert cbom.status_code == 409
        assert cbom.json()["error"]["code"] == "result_unavailable"


def test_queue_transitions_and_concurrent_capacity() -> None:
    entered = threading.Event()
    release = threading.Event()
    seen: list[Path] = []

    def blocking_processor(path: Path, settings: ApiSettings) -> JobOutcome:
        seen.append(path)
        entered.set()
        if not release.wait(5):
            raise RuntimeError("test worker was not released")
        return process_archive(path, settings)

    app = create_app(ApiSettings(workers=1, queued_jobs=1), processor=blocking_processor)
    data = _zip({"app.py": _SOURCE})
    with _client(app) as client:
        directory = app.state.jobs.directory
        try:
            first = _submit(client, data)
            assert first.status_code == 202 and first.json()["state"] == "queued"
            assert entered.wait(2)
            url = first.headers["location"]
            assert _poll(client, url, {"running"})["started_at"] is not None
            assert client.get(f"{url}/findings").json()["error"]["code"] == "result_not_ready"
            second = _submit(client, data)
            queued = second.headers["location"]
            assert client.get(queued).json()["state"] == "queued"
            assert client.get("/api/v1/health").status_code == 200
            over = _submit(client, data)
            assert over.status_code == 429
            assert over.headers["Retry-After"] == "1"
            assert over.json()["error"]["code"] == "capacity_exceeded"
            assert len(tuple(directory.iterdir())) == 2
        finally:
            release.set()
        assert _poll(client, url)["state"] == _poll(client, queued)["state"] == "completed"
        assert all(not path.exists() for path in seen)
    assert not directory.exists()


def test_terminal_retention_and_result_budget() -> None:
    store = MemoryJobStore(retained_jobs=1)
    config = ApiSettings(retained_jobs=1, max_result_bytes=900)
    with _client(create_app(config, store=store)) as client:
        data = _zip({"app.py": _SOURCE})
        previous = _submit(client, data).headers["location"]
        first = _poll(client, previous)
        assert first["state"] == "partial"
        assert first["available_results"] == [Artifact.FINDINGS]
        assert {item["code"] for item in first["diagnostics"]} == {"result_limit"}
        newest = _submit(client, data).headers["location"]
        assert _poll(client, newest)["state"] == "partial"
        assert client.get(previous).json()["error"]["code"] == "scan_not_found"


def test_worker_exception_is_sanitized_and_worker_recovers() -> None:
    attempts = 0

    def transient_failure(path: Path, settings: ApiSettings) -> JobOutcome:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError(f"secret-exception-canary at {path}")
        return process_archive(path, settings)

    with _client(create_app(ApiSettings(workers=1), processor=transient_failure)) as client:
        zip_data = _zip({"app.py": _SOURCE})
        failed = _poll(client, _submit(client, zip_data).headers["location"])
        assert failed["state"] == "failed" and failed["diagnostics"][0]["code"] == "scan_failed"
        assert "secret-exception-canary" not in str(failed)
        assert not list(client.app.state.jobs.directory.iterdir())
        assert _poll(client, _submit(client, zip_data).headers["location"])["state"] == "completed"
