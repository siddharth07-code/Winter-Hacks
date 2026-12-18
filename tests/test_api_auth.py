from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from test_api import _poll

from ecdat.api import create_app
from ecdat.api_auth import CognitoVerifier
from ecdat.api_models import ApiSettings

_ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TestPool"
_CLIENT = "testclient"
_BASE = "http://127.0.0.1:8000"


class FixtureJwks(jwt.PyJWKClient):
    def __init__(self, key):
        super().__init__(f"{_ISSUER}/.well-known/jwks.json")
        self.key = key
        self.downloads = 0

    def fetch_data(self):
        self.downloads += 1
        key = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        jwks = {"keys": [{**key, "kid": "test", "use": "sig", "alg": "RS256"}]}
        self.jwk_set_cache.put(jwks)
        return jwks


def token(private_key, **changes):
    now = datetime.now(UTC)
    claims = {
        "iss": _ISSUER,
        "token_use": "access",
        "client_id": _CLIENT,
        "sub": "alice",
        "iat": now,
        "exp": now + timedelta(minutes=5),
        **changes,
    }
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "test"})


def bearer(value):
    return {"Authorization": f"Bearer {value}"}


@pytest.fixture(scope="module")
def private_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def test_jwt_verification_caches_keys_and_rejects_invalid_claims(private_key):
    keys = FixtureJwks(private_key)
    verify = CognitoVerifier(_ISSUER, _CLIENT, keys)
    assert verify(token(private_key)) == "alice"
    for invalid in (
        "not.a.jwt",
        token(private_key, exp=datetime.now(UTC) - timedelta(seconds=1)),
        token(private_key, client_id="other-client"),
        token(private_key, iss=f"{_ISSUER}-other"),
        token(private_key, token_use="id", aud=_CLIENT),
        token(private_key, aud="another-resource"),
        token(private_key, sub=""),
        token(rsa.generate_private_key(public_exponent=65537, key_size=2048)),
        jwt.encode({"exp": 2**31}, b"x" * 32, algorithm="HS256"),
    ):
        assert verify(invalid) is None
    assert keys.downloads == 1


def test_every_scan_endpoint_requires_verified_owner(private_key, monkeypatch):
    verifier = CognitoVerifier(_ISSUER, _CLIENT, FixtureJwks(private_key))
    app = create_app(ApiSettings(), verify_token=verifier)
    alice = bearer(token(private_key))
    bob = {**bearer(token(private_key, sub="bob")), "X-User-Id": "alice"}
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("app.py", "import hashlib\nhashlib.md5(b'demo')\n")
    with TestClient(app, base_url=_BASE) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/upload-limits").status_code == 401
        missing = client.post("/api/v1/scans", content=archive.getvalue())
        assert missing.status_code == 401 and missing.headers["WWW-Authenticate"] == "Bearer"
        assert list(app.state.jobs.directory.iterdir()) == []
        created = client.post(
            "/api/v1/scans",
            content=archive.getvalue(),
            headers={**alice, "Content-Type": "application/zip", "X-User-Id": "bob"},
        )
        assert created.status_code == 202
        path = created.headers["Location"]
        client.headers.update(alice)
        assert _poll(client, path)["state"] == "completed"
        finding = client.get(f"{path}/findings").json()["findings"][0]["finding_id"]
        nonexistent = f"/api/v1/scans/{uuid4()}"
        for suffix in (
            "",
            "/findings",
            "/assessment",
            "/graph",
            "/cbom",
            f"/findings/{finding}/guidance",
        ):
            denied = client.get(path + suffix, headers=bob)
            unknown = client.get(nonexistent + suffix, headers=bob)
            assert denied.status_code == unknown.status_code == 404
            assert denied.json() == unknown.json()
            assert client.get(path + suffix, headers=bearer("invalid")).status_code == 401
            if not suffix.endswith("/guidance"):
                owner = client.get(path + suffix)
                assert owner.status_code == 200 and owner.headers["Cache-Control"] == "no-store"
        assert created.json().keys().isdisjoint({"owner", "sub", "user_id"})
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "")
    with TestClient(create_app(ApiSettings()), base_url=_BASE) as client:
        assert client.get("/api/v1/upload-limits", headers=alice).status_code == 401
