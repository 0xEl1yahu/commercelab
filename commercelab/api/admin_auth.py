"""Admin sign-in as FastAPI sees it: verify the JWT Better Auth issued.

Better Auth runs in the Next.js server and signs short-lived EdDSA tokens.
FastAPI never touches its tables; it fetches the public JWKS over HTTP, caches
it, and checks every request's `Authorization: Bearer <jwt>`.

Every failure is an InvalidAdminToken, which `require_admin` turns into a 401
with a fixed message. The reason is logged at debug level, never sent.
"""

import json
import logging
import threading
import time
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Literal, NamedTuple

import jwt
from fastapi import Depends, Header, HTTPException

from commercelab.config import settings

log = logging.getLogger(__name__)

# The only accepted signing algorithm. Never derived from the token's header.
ALGORITHMS = ["EdDSA"]
# Seconds of clock skew tolerated on exp/iat. Next.js and FastAPI share a host
# or a Compose network, so this stays small.
LEEWAY_SECONDS = 5
UserRole = Literal["customer", "admin"]
VALID_ROLES: frozenset[str] = frozenset({"customer", "admin"})


class AuthPrincipal(NamedTuple):
    user_id: str
    role: UserRole
    expires_at: datetime


# Backwards-compatible alias for existing callers and tests.
AdminPrincipal = AuthPrincipal


class InvalidAdminToken(Exception):
    """The token is missing, malformed, expired, mis-signed or for someone else."""


def fetch_jwks_over_http() -> dict:
    with urllib.request.urlopen(settings.auth_jwks_url, timeout=3) as response:
        return json.load(response)


class TokenVerifier:
    """Checks tokens against a cached JWKS. Safe to share across threads."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        fetch_jwks: Callable[[], dict],
        min_refetch_seconds: float = 30.0,
        initial_backoff_seconds: float = 5.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._issuer = issuer
        self._audience = audience
        self._fetch_jwks = fetch_jwks
        self._min_refetch = min_refetch_seconds
        self._backoff = initial_backoff_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._keys: dict[str, jwt.PyJWK] | None = None  # replaced whole, never mutated
        self._last_refetch: float | None = None
        self._last_attempt: float | None = None  # failed initial loads only matter

    def verify(self, token: str) -> AdminPrincipal:
        try:
            header = jwt.get_unverified_header(token)
        except Exception as exc:
            raise InvalidAdminToken("unreadable token") from exc
        if header.get("alg") not in ALGORITHMS:
            raise InvalidAdminToken("algorithm not allowed")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise InvalidAdminToken("token has no kid")

        key = self._key_for(kid)
        try:
            claims = jwt.decode(
                token,
                key.key,
                algorithms=ALGORITHMS,
                issuer=self._issuer,
                audience=self._audience,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except Exception as exc:  # PyJWTError, plus anything odd a hostile token provokes
            raise InvalidAdminToken(f"token rejected: {type(exc).__name__}") from exc

        sub = claims["sub"]
        if not isinstance(sub, str) or not sub:
            raise InvalidAdminToken("bad subject")
        role = claims.get("role")
        if not isinstance(role, str) or role not in VALID_ROLES:
            raise InvalidAdminToken("bad role")
        return AuthPrincipal(sub, role, datetime.fromtimestamp(claims["exp"], tz=UTC))

    def _key_for(self, kid: str) -> jwt.PyJWK:
        # Known kid: no lock, so verification never waits on a fetch in flight.
        # `_keys` is replaced whole, so this read is safe.
        keys = self._keys
        if keys is not None and kid in keys:
            return keys[kid]
        with self._lock:
            keys = self._keys  # another thread may have just loaded it
            if keys is not None and kid in keys:
                return keys[kid]
            now = self._clock()
            if keys is None:
                # Nothing cached yet: every attempt counts, so a failing JWKS
                # endpoint costs one fetch per backoff, however many tokens arrive.
                if self._last_attempt is not None and now - self._last_attempt < self._backoff:
                    raise InvalidAdminToken("JWKS unavailable, backing off")
                self._last_attempt = now
            else:
                if self._last_refetch is not None and now - self._last_refetch < self._min_refetch:
                    raise InvalidAdminToken("unknown kid")
                self._last_refetch = now  # a failed attempt counts too
            self._load()
            key = self._keys.get(kid)
        if key is None:
            raise InvalidAdminToken("unknown kid")
        return key

    def _load(self) -> None:
        """Fetch and parse the JWKS. On any failure the cached keys stay as they were."""
        try:
            jwk_set = jwt.PyJWKSet.from_dict(self._fetch_jwks())
        except Exception as exc:
            raise InvalidAdminToken(f"JWKS unavailable: {type(exc).__name__}") from exc
        self._keys = {k.key_id: k for k in jwk_set.keys if k.key_id}


_verifier: TokenVerifier | None = None
_verifier_lock = threading.Lock()


def get_verifier() -> TokenVerifier:
    """The process-wide verifier, built from settings on first use. Tests override it."""
    global _verifier
    with _verifier_lock:
        if _verifier is None:
            _verifier = TokenVerifier(
                issuer=settings.auth_issuer,
                audience=settings.auth_audience,
                fetch_jwks=fetch_jwks_over_http,
            )
        return _verifier


def require_auth(
    verifier: Annotated[TokenVerifier, Depends(get_verifier)],
    authorization: Annotated[str | None, Header()] = None,
) -> AuthPrincipal:
    try:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token or " " in token:
            raise InvalidAdminToken("no bearer token")
        return verifier.verify(token)
    except InvalidAdminToken as exc:
        log.debug("auth rejected: %s", exc)
        raise HTTPException(
            status_code=401, detail="Sign in required", headers={"WWW-Authenticate": "Bearer"}
        ) from None


def optional_auth(
    verifier: Annotated[TokenVerifier, Depends(get_verifier)],
    authorization: Annotated[str | None, Header()] = None,
) -> AuthPrincipal | None:
    if authorization is None:
        return None
    return require_auth(verifier, authorization)


Authenticated = Annotated[AuthPrincipal, Depends(require_auth)]
OptionalAuth = Annotated[AuthPrincipal | None, Depends(optional_auth)]


def require_admin(principal: Authenticated) -> AuthPrincipal:
    if principal.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return principal


Admin = Annotated[AuthPrincipal, Depends(require_admin)]
