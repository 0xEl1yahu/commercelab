"""Application settings, read from environment variables or a local .env file.

Field names map to env vars case-insensitively: database_url <- DATABASE_URL.
Invalid values (e.g. APP_ENV=prod) fail at import time instead of at first use.
"""

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://localhost/commercelab"
    app_env: Literal["demo", "live"] = "demo"
    db_pool_min: int = 1
    db_pool_max: int = 10
    # How long checkout holds stock for an order awaiting payment. After this,
    # scripts/reconcile.py may release it (only once the provider confirms the
    # customer wasn't charged).
    reservation_hold_minutes: int = Field(default=15, gt=0)
    # Demo only: the share of payments the simulated provider declines. The
    # storefront's e2e tests set 0, so no test depends on a decline by chance.
    simulated_decline_percent: int = Field(default=5, ge=0, le=100)

    cancel_undo_minutes: int = Field(default=30, gt=0)

    # Admin sign-in: FastAPI verifies the JWTs Better Auth (in Next.js) issues,
    # using only its public JWKS over HTTP. Issuer and audience are Better
    # Auth's BETTER_AUTH_URL. In Compose the JWKS URL is http://web:3000/api/auth/jwks.
    auth_jwks_url: str = "http://127.0.0.1:3000/api/auth/jwks"
    auth_issuer: str = "http://127.0.0.1:3000"
    auth_audience: str = "http://127.0.0.1:3000"


settings = Settings()
