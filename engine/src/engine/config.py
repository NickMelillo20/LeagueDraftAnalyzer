"""Application settings, loaded from environment variables (or the repo-root .env file).

Why pydantic-settings: every setting is declared once, with a type, and validated at startup.
A typo'd or missing variable fails loudly instead of surfacing later as a confusing bug.

Why SecretStr for the API key: printing or logging the settings object shows '**********'
instead of the key, so it can't leak into logs or error pages by accident. Code that truly
needs the value must call `.get_secret_value()` explicitly.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolved from this file's location (engine/src/engine/config.py -> repo root), so the
# .env is found no matter which folder you run pytest, alembic or uvicorn from.
REPO_ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Real environment variables always take priority over the file.
        env_file=REPO_ROOT_ENV_FILE,
        extra="ignore",
    )

    # Required, with no default: a missing DATABASE_URL fails loudly at startup instead
    # of silently connecting with someone's dev credentials. SecretStr masks the password.
    database_url: SecretStr

    @field_validator("database_url", mode="after")
    @classmethod
    def _fix_up_hosted_database_url(cls, value: SecretStr) -> SecretStr:
        """Make the URL a hosting provider hands out work with this project.

        1. Hosts (Neon, Render, Heroku...) give `postgres://` or `postgresql://` URLs.
           SQLAlchemy would then look for the psycopg2 driver, which is not installed, so
           name the driver we do use.
        2. Neon's pooled host (`-pooler`) shares server connections between clients without
           resetting session settings. A restore that empties `search_path` can then break
           later connections ("no schema has been selected to create in"). The engine keeps
           its own small connection pool, so it uses the direct host instead.
        """
        url = value.get_secret_value()
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                url = "postgresql+psycopg://" + url[len(prefix) :]
                break
        if ".neon.tech" in url:
            url = url.replace("-pooler.", ".", 1)
        return SecretStr(url)

    # Optional for now: the API and tests run without it. Ingestion (M3) will require it.
    riot_api_key: SecretStr | None = None
    riot_platform: str = "na1"
    riot_region: str = "americas"
    # "development" (expires daily, ~50 requests/min) or "production" (approved key).
    riot_key_type: str = "development"
    min_tier: str = "EMERALD"


@lru_cache
def get_settings() -> Settings:
    """Build settings once and reuse them (reading the env on every call is wasteful)."""
    return Settings()
