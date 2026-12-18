"""Local-only signed Cognito protocol fixture for Playwright."""

import secrets
from datetime import UTC, datetime, timedelta

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Request
from fastapi.responses import JSONResponse

from ecdat.api import create_app
from ecdat.api_auth import CognitoVerifier

ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TestPool"
CLIENT = "testclient"
private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
public_key = jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
keys = {"keys": [{**public_key, "kid": "test", "alg": "RS256", "use": "sig"}]}
refresh_tokens: dict[str, str] = {}


class FixtureKeys(jwt.PyJWKClient):
    def fetch_data(self):
        self.jwk_set_cache.put(keys)
        return keys


app = create_app(verify_token=CognitoVerifier(ISSUER, CLIENT, FixtureKeys(ISSUER)))


def token(subject, **claims):
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": subject, "iss": ISSUER, "iat": now, "exp": now + timedelta(minutes=5), **claims},
        private_key,
        algorithm="RS256",
        headers={"kid": "test"},
    )


@app.get("/test-auth/jwks")
def jwks():
    return keys


@app.get("/test-auth/access")
def access(subject: str = "alice"):
    return {"accessToken": token(subject, token_use="access", client_id=CLIENT)}


@app.post("/test-auth/direct")
async def direct(request: Request):
    body = await request.json()
    operation = request.headers["x-amz-target"].split(".")[-1]
    assert body["ClientId"] == CLIENT

    def reject(reason):
        return JSONResponse({"__type": reason, "message": "private diagnostic"}, status_code=400)

    if operation == "RevokeToken":
        refresh_tokens.pop(body["Token"], None)
        return {}
    if operation == "GetTokensFromRefreshToken":
        subject = refresh_tokens.pop(body["RefreshToken"], None)
        if not subject:
            return reject("NotAuthorizedException")
    elif operation == "InitiateAuth":
        assert body["AuthFlow"] == "USER_PASSWORD_AUTH"
        params = body["AuthParameters"]
        subject = params["USERNAME"].split("@")[0]
        if params["PASSWORD"] != "Fixture!123":
            return reject("NotAuthorizedException")
        if subject == "challenge":
            return {"ChallengeName": "SMS_MFA"}
    else:
        assert body["Username"].endswith("@example.test")
        if operation == "SignUp":
            assert body["UserAttributes"] == [{"Name": "email", "Value": body["Username"]}]
            assert body["Password"] == "Fixture!123"
            return {"UserConfirmed": False}
        if operation in {"ConfirmSignUp", "ConfirmForgotPassword"}:
            if body["ConfirmationCode"] != "123456":
                return reject("CodeMismatchException")
            if operation == "ConfirmForgotPassword":
                assert body["Password"] == "Fixture!123"
        else:
            assert operation in {"ForgotPassword", "ResendConfirmationCode"}
        return {}
    refresh = secrets.token_urlsafe()
    refresh_tokens[refresh] = subject
    return {
        "AuthenticationResult": {
            "AccessToken": token(
                subject, token_use="access", client_id=CLIENT, jti=secrets.token_hex(8)
            ),
            "IdToken": token(
                "other" if subject == "mismatch" else subject, token_use="id", aud=CLIENT
            ),
            "RefreshToken": refresh,
        }
    }
