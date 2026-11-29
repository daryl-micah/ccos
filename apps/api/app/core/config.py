from decimal import Decimal
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: str = "development"
    api_v1_prefix: str = "/api/v1"

    database_url: str = "postgresql+asyncpg://ccos:ccos@localhost:5433/ccos"

    @field_validator("database_url")
    @classmethod
    def _use_asyncpg_driver(cls, v: str) -> str:
        # Heroku Postgres sets DATABASE_URL with the plain postgres:// (or
        # postgresql://) scheme; SQLAlchemy's async engine needs the asyncpg
        # driver named explicitly.
        for scheme in ("postgres://", "postgresql://"):
            if v.startswith(scheme):
                return "postgresql+asyncpg://" + v[len(scheme) :]
        return v

    # Instagram (Phase 3). A single shared/server-side account authenticates all
    # collection. Username/password is tried first; if that login fails (2FA,
    # challenge, block), it falls back to ``instagram_sessionid`` (a browser
    # sessionid cookie, the more reliable method). The resulting session is
    # persisted under ``instagram_session_dir`` (password is never stored).
    instagram_username: str = ""
    instagram_password: str = ""
    instagram_sessionid: str = ""
    instagram_session_dir: str = "instagram_sessions"

    # Official Instagram API (Instagram API with Instagram Login). Creators
    # authorize their own professional account; see services/instagram_api.py.
    # ``instagram_redirect_uri`` is the public URL of this API's
    # ``/api/v1/instagram/oauth/callback`` and must match the Meta app config.
    # ``instagram_token_key``: comma-separated Fernet keys, newest first
    # (MultiFernet rotation). Losing every key loses every connection.
    meta_app_id: str = ""
    meta_app_secret: str = ""
    instagram_redirect_uri: str = ""
    instagram_token_key: str = ""
    instagram_official_enabled: bool = False
    instagram_scrape_fallback_enabled: bool = True
    # Public web origin, for connect links and the data-deletion status URL.
    web_base_url: str = "http://localhost:3000"

    # YouTube collector (Phase 4). Uses a server-side YouTube Data API v3 key
    # for public channel and video statistics; no creator OAuth in v1.
    youtube_api_key: str = ""
    youtube_recent_video_limit: int = 30

    # AI layer (Phase 8) — powered by Groq. Leave the key blank to disable.
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # Clerk auth (multi-tenancy rollout, Phase 2). The secret key also
    # authenticates the JWKS fetch at ``clerk_jwks_url`` — using Clerk's
    # Backend API JWKS endpoint means we verify tokens without needing to
    # know the instance's frontend-api/custom domain.
    clerk_secret_key: str = ""
    clerk_jwks_url: str = "https://api.clerk.com/v1/jwks"

    # Google Sheets push (per-user OAuth, scope drive.file). Leave any blank to
    # disable the feature. ``google_token_key`` is a comma-separated list of
    # Fernet keys (newest first) encrypting stored refresh tokens and signing
    # OAuth state; prepend a new key to rotate.
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""  # https://<web>/api/v1/integrations/google/callback
    google_token_key: str = ""

    @property
    def google_enabled(self) -> bool:
        return bool(
            self.google_client_id
            and self.google_client_secret
            and self.google_redirect_uri
            and self.google_token_key
        )

    # TDS suggestion rules (services/tds.py). Product-owner brief, NOT verified
    # law — a CA must confirm sections, rates and thresholds before relying on
    # them. Thresholds are per payee, per FY, per section (cumulative).
    tds_194j_rate: Decimal = Decimal("0.10")  # cash fees (professional services)
    tds_194j_threshold: Decimal = Decimal("50000")
    tds_194r_rate: Decimal = Decimal("0.10")  # barter (benefit / perquisite)
    tds_194r_threshold: Decimal = Decimal("20000")
    tds_no_pan_rate: Decimal = Decimal("0.20")  # Sec 206AA: higher of this vs section rate
    # True: the FY threshold still applies to payees without a PAN; False:
    # deduct at the no-PAN rate from the first rupee.
    tds_no_pan_floor_applies: bool = True

    # Comma-separated string in env (CORS_ORIGINS); use ``cors_origins`` for the list.
    cors_origins_raw: str = Field(default="http://localhost:3000", validation_alias="CORS_ORIGINS")

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins_raw.split(",") if o.strip()]

    @property
    def sync_database_url(self) -> str:
        """Sync URL (psycopg/psycopg2 style) for tooling that needs it."""
        return self.database_url.replace("+asyncpg", "")

    @property
    def db_connect_args(self) -> dict:
        """asyncpg connect kwargs. Heroku Postgres requires SSL; local Docker
        Postgres doesn't support it."""
        return {"ssl": "require"} if self.env == "production" else {}


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
