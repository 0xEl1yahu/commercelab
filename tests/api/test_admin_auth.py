"""Tests for api/admin_auth.py: verifying Better Auth JWTs (EdDSA, via JWKS)."""

import base64
import threading
import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from fastapi.testclient import TestClient

from commercelab.api import admin_auth
from commercelab.api.admin_auth import Admin, InvalidAdminToken, TokenVerifier

ISSUER = "http://auth.test"
AUDIENCE = "http://auth.test"


def _public_jwk(key: Ed25519PrivateKey, kid: str) -> dict:
    raw = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    x = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    return {"kty": "OKP", "crv": "Ed25519", "x": x, "kid": kid, "alg": "EdDSA"}


def _claims(**over) -> dict:
    now = int(time.time())
    base = {"sub": "user-1", "iss": ISSUER, "aud": AUDIENCE, "iat": now, "exp": now + 900}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def sign(claims, key, kid="k1", alg="EdDSA"):
    headers = {"kid": kid} if kid else {}
    return jwt.encode(claims, key, algorithm=alg, headers=headers)


class Fetcher:
    """A fake JWKS endpoint that counts calls and can serve a different set each time."""

    def __init__(self, *sets):
        self.sets = list(sets)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.sets[min(self.calls, len(self.sets)) - 1]


@pytest.fixture
def key():
    return Ed25519PrivateKey.generate()


@pytest.fixture
def fetcher(key):
    return Fetcher({"keys": [_public_jwk(key, "k1")]})


@pytest.fixture
def verifier(fetcher):
    return TokenVerifier(issuer=ISSUER, audience=AUDIENCE, fetch_jwks=fetcher)


def test_valid_token_returns_principal(verifier, key):
    claims = _claims()
    principal = verifier.verify(sign(claims, key))
    assert principal.user_id == "user-1"
    assert int(principal.expires_at.timestamp()) == claims["exp"]
    assert principal.expires_at.tzinfo is not None


def test_expired_token_is_rejected(verifier, key):
    token = sign(_claims(exp=int(time.time()) - 60), key)
    with pytest.raises(InvalidAdminToken):
        verifier.verify(token)


@pytest.mark.parametrize(
    "over",
    [{"iss": "http://evil.test"}, {"aud": "http://evil.test"}, {"iss": None}, {"aud": None}],
)
def test_wrong_issuer_or_audience_is_rejected(verifier, key, over):
    with pytest.raises(InvalidAdminToken):
        verifier.verify(sign(_claims(**over), key))


@pytest.mark.parametrize("over", [{"sub": None}, {"exp": None}])
def test_missing_required_claim_is_rejected(verifier, key, over):
    with pytest.raises(InvalidAdminToken):
        verifier.verify(sign(_claims(**over), key))


def test_hs256_and_none_algorithms_are_rejected(verifier, key, fetcher):
    # Alg confusion: HMAC-sign with the public key's bytes as the secret.
    secret = base64.urlsafe_b64decode(fetcher.sets[0]["keys"][0]["x"] + "==")
    hs = jwt.encode(_claims(), secret, algorithm="HS256", headers={"kid": "k1"})
    with pytest.raises(InvalidAdminToken):
        verifier.verify(hs)
    none = jwt.encode(_claims(), None, algorithm="none", headers={"kid": "k1"})
    with pytest.raises(InvalidAdminToken):
        verifier.verify(none)


def test_algorithm_pin_holds_even_if_the_jwks_offers_a_shared_secret(key):
    # A JWKS that (wrongly) lists a symmetric key must not make HS256 acceptable.
    secret = b"s" * 32
    oct_jwk = {"kty": "oct", "kid": "hs", "k": base64.urlsafe_b64encode(secret).decode()}
    v = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, fetch_jwks=lambda: {"keys": [oct_jwk]}
    )
    hs = jwt.encode(_claims(), secret, algorithm="HS256", headers={"kid": "hs"})
    with pytest.raises(InvalidAdminToken):
        v.verify(hs)


def test_signature_from_another_key_is_rejected(verifier):
    with pytest.raises(InvalidAdminToken):
        verifier.verify(sign(_claims(), Ed25519PrivateKey.generate()))


def test_token_without_kid_or_garbage_is_rejected(verifier, key):
    with pytest.raises(InvalidAdminToken):
        verifier.verify(sign(_claims(), key, kid=None))
    for junk in ["", "abc", "a.b.c", "....", "é.é.é"]:
        with pytest.raises(InvalidAdminToken):
            verifier.verify(junk)


def test_jwks_fetch_failure_is_invalid_token_not_a_crash(key):
    def boom():
        raise OSError("connection refused")

    v = TokenVerifier(issuer=ISSUER, audience=AUDIENCE, fetch_jwks=boom)
    with pytest.raises(InvalidAdminToken):
        v.verify(sign(_claims(), key))


def test_malformed_jwks_is_invalid_token(key):
    v = TokenVerifier(issuer=ISSUER, audience=AUDIENCE, fetch_jwks=lambda: {"nope": 1})
    with pytest.raises(InvalidAdminToken):
        v.verify(sign(_claims(), key))


def test_failed_refetch_keeps_the_cached_keys(key):
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) > 1:
            raise OSError("down")
        return {"keys": [_public_jwk(key, "k1")]}

    v = TokenVerifier(issuer=ISSUER, audience=AUDIENCE, fetch_jwks=flaky)
    v.verify(sign(_claims(), key))
    with pytest.raises(InvalidAdminToken):
        v.verify(sign(_claims(), key, kid="unknown"))
    assert v.verify(sign(_claims(), key)).user_id == "user-1"


def test_keys_are_cached_between_verifications(verifier, key, fetcher):
    verifier.verify(sign(_claims(), key))
    verifier.verify(sign(_claims(), key))
    assert fetcher.calls == 1


def test_unknown_kid_refetches_jwks_once():
    k1, k2 = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    fetcher = Fetcher(
        {"keys": [_public_jwk(k1, "k1")]},
        {"keys": [_public_jwk(k1, "k1"), _public_jwk(k2, "k2")]},
    )
    v = TokenVerifier(issuer=ISSUER, audience=AUDIENCE, fetch_jwks=fetcher)
    v.verify(sign(_claims(), k1))
    assert v.verify(sign(_claims(), k2, kid="k2")).user_id == "user-1"
    assert fetcher.calls == 2


def test_unknown_kid_does_not_refetch_more_than_every_30s(key):
    now = [1000.0]
    fetcher = Fetcher({"keys": [_public_jwk(key, "k1")]})
    v = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, fetch_jwks=fetcher, clock=lambda: now[0]
    )
    bad = sign(_claims(), key, kid="nope")
    for _ in range(2):
        with pytest.raises(InvalidAdminToken):
            v.verify(bad)
    assert fetcher.calls == 2  # initial load + one refetch, not three
    now[0] += 31
    with pytest.raises(InvalidAdminToken):
        v.verify(bad)
    assert fetcher.calls == 3


def test_failing_first_load_is_rate_limited(key):
    now = [1000.0]
    calls = []

    def down():
        calls.append(1)
        raise OSError("down")

    v = TokenVerifier(issuer=ISSUER, audience=AUDIENCE, fetch_jwks=down, clock=lambda: now[0])
    forged = sign(_claims(), key, kid="anything")
    for _ in range(50):
        with pytest.raises(InvalidAdminToken):
            v.verify(forged)
    assert len(calls) == 1
    now[0] += 6
    with pytest.raises(InvalidAdminToken):
        v.verify(forged)
    assert len(calls) == 2


def test_known_kid_does_not_wait_for_a_refetch_in_flight(key):
    entered, release = threading.Event(), threading.Event()
    calls = []

    def fetch():
        calls.append(1)
        if len(calls) > 1:
            entered.set()
            release.wait(5)
        return {"keys": [_public_jwk(key, "k1")]}

    v = TokenVerifier(issuer=ISSUER, audience=AUDIENCE, fetch_jwks=fetch)
    v.verify(sign(_claims(), key))
    slow = threading.Thread(
        target=lambda: pytest.raises(
            InvalidAdminToken, v.verify, sign(_claims(), key, kid="unknown")
        )
    )
    slow.start()
    assert entered.wait(5)
    done = []
    fast = threading.Thread(target=lambda: done.append(v.verify(sign(_claims(), key))))
    fast.start()
    fast.join(2)
    finished = not fast.is_alive()
    release.set()
    slow.join(5)
    assert finished and done[0].user_id == "user-1"


def _app(verifier) -> TestClient:
    app = FastAPI()

    @app.get("/probe")
    def probe(admin: Admin):
        return {"user": admin.user_id}

    app.dependency_overrides[admin_auth.get_verifier] = lambda: verifier
    return TestClient(app)


def test_missing_or_malformed_header_is_401_with_www_authenticate(verifier, key):
    client = _app(verifier)
    good = sign(_claims(), key)
    for headers in [
        {},
        {"Authorization": ""},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer "},
        {"Authorization": f"Basic {good}"},
        {"Authorization": good},
        {"Authorization": "Bearer not-a-jwt"},
        {"Authorization": f"Bearer {good} extra"},
    ]:
        r = client.get("/probe", headers=headers)
        assert r.status_code == 401, headers
        assert r.headers["www-authenticate"] == "Bearer"
        assert r.json() == {"detail": "Sign in required"}


def test_valid_bearer_token_passes(verifier, key):
    r = _app(verifier).get("/probe", headers={"Authorization": f"Bearer {sign(_claims(), key)}"})
    assert r.status_code == 200
    assert r.json() == {"user": "user-1"}


def test_bearer_scheme_is_case_insensitive(verifier, key):
    r = _app(verifier).get("/probe", headers={"Authorization": f"bearer {sign(_claims(), key)}"})
    assert r.status_code == 200
