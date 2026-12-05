"""Test helpers for Microsoft sign-in: a throwaway RSA key, a fake JWKS client and ID-token factory."""
import time
from types import SimpleNamespace

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth import Auth, AuthConfig

TENANT = "11111111-2222-3333-4444-555555555555"
OTHER_TENANT = "99999999-8888-7777-6666-555555555555"
CLIENT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
KID = "test-key-1"

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
WRONG_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJWKS:
    """Stands in for jwt.PyJWKClient: knows one key id."""

    def get_signing_key_from_jwt(self, token):
        kid = jwt.get_unverified_header(token).get("kid")
        if kid != KID:
            raise jwt.PyJWKClientError(f"Unable to find a signing key that matches: {kid!r}")
        return SimpleNamespace(key=KEY.public_key())


def config(**over) -> AuthConfig:
    base = dict(mode="entra", tenant_id=TENANT, client_id=CLIENT, client_secret="s3cret",
                redirect_uri="http://localhost:5070/auth/callback", session_secret="x" * 40)
    base.update(over)
    return AuthConfig(**base)


def id_token(nonce="n", key=KEY, kid=KID, alg="RS256", **over) -> str:
    now = int(time.time())
    claims = {"iss": f"https://login.microsoftonline.com/{TENANT}/v2.0", "aud": CLIENT, "tid": TENANT,
              "sub": "sub-1", "oid": "0a0a0a0a-0000-4000-8000-00000000a001", "name": "Avery Quinn", "preferred_username": "avery@firm.example",
              "iat": now, "nbf": now, "exp": now + 3600, "nonce": nonce}
    claims.update(over)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": kid})


class TokenEndpoint:
    """Fake POST to Microsoft's token endpoint; records what we sent."""

    def __init__(self, token_fn=None, status=200):
        self.token_fn = token_fn
        self.status = status
        self.calls = []

    def __call__(self, url, data):
        self.calls.append((url, data))
        body = {"id_token": self.token_fn(data)} if self.token_fn else {"error": "invalid_grant"}
        return SimpleNamespace(status_code=self.status, json=lambda: body)


def entra_auth(endpoint=None, **cfg_over) -> Auth:
    return Auth(config(**cfg_over), jwks_client=FakeJWKS(), http_post=endpoint or TokenEndpoint())


AVERY_OID = "0a0a0a0a-0000-4000-8000-00000000a001"
BOB_OID = "0b0b0b0b-0000-4000-8000-00000000b002"


def sign_in(client, name="Avery Quinn", username="avery@firm.example", tid=TENANT, exp_in=3600, oid=AVERY_OID,
            claims=None):
    """Create a server-side session and put its id in the cookie (for tests that aren't about the flow)."""
    auth = client.application.extensions["qo_auth"]
    user = {"oid": oid, "tid": tid, "name": name, "username": username, "claims": claims or {"oid": oid}}
    sid = auth.sessions.create(user, exp_in)
    with client.session_transaction() as s:
        s["sid"] = sid
    return sid
