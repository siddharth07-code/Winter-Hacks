"""Cognito access-token verification for protected API routes."""

from __future__ import annotations

import re
from collections.abc import Callable
from threading import Lock
from time import monotonic

import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWTError

from .local_env import root_environment

VerifyToken = Callable[[str], str | None]


class CognitoVerifier:
    def __init__(self, issuer: str, client_id: str, jwks: PyJWKClient | None = None):
        self.issuer = issuer
        self.client_id = client_id
        self.jwks = jwks or PyJWKClient(f"{issuer}/.well-known/jwks.json", timeout=3)
        self._lock = Lock()
        self._next_refresh = 0.0

    def __call__(self, token: str) -> str | None:
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256":
                return None
            kid = header.get("kid")
            if not isinstance(kid, str) or not 1 <= len(kid) <= 128:
                return None
            with self._lock:
                keys = self.jwks.get_signing_keys()
                key = next((key for key in keys if key.key_id == kid), None)
                if key is None and monotonic() >= self._next_refresh:
                    self._next_refresh = monotonic() + 30
                    keys = self.jwks.get_signing_keys(refresh=True)
                    key = next((key for key in keys if key.key_id == kid), None)
            if key is None:
                return None
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                issuer=self.issuer,
                options={"require": ["iss", "exp", "sub", "token_use", "client_id"]},
            )
            if claims["token_use"] != "access" or claims["client_id"] != self.client_id:
                return None
            sub = claims["sub"]
            return sub if isinstance(sub, str) and 1 <= len(sub) <= 128 else None
        except (PyJWTError, OSError, ValueError):
            return None


def configured_verifier() -> CognitoVerifier | None:
    env = root_environment()
    region = env.get("COGNITO_REGION") or ""
    pool = env.get("COGNITO_USER_POOL_ID") or ""
    client = env.get("COGNITO_APP_CLIENT_ID") or ""
    if (
        not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-\d+", region)
        or not re.fullmatch(re.escape(region) + r"_[A-Za-z0-9]+", pool)
        or not re.fullmatch(r"[a-z0-9]{1,128}", client)
    ):
        return None
    return CognitoVerifier(f"https://cognito-idp.{region}.amazonaws.com/{pool}", client)
