"""Guards for requirement #13: secrets must never be printed, serialized or silently defaulted."""

import pytest
from pydantic import ValidationError

from engine.config import REPO_ROOT_ENV_FILE, Settings

FAKE_KEY = "RGAPI-00000000-test-test-test-000000000000"
FAKE_DB_PASSWORD = "not-a-real-password"
FAKE_DB_URL = f"postgresql+psycopg://lda:{FAKE_DB_PASSWORD}@localhost:5432/lda"


@pytest.fixture
def db_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", FAKE_DB_URL)


def _assert_masked(settings: Settings, secret: str) -> None:
    assert secret not in repr(settings)
    assert secret not in str(settings)
    assert secret not in settings.model_dump_json()


def test_api_key_is_masked_but_readable_on_request(db_url, monkeypatch) -> None:
    monkeypatch.setenv("RIOT_API_KEY", FAKE_KEY)
    settings = Settings(_env_file=None)

    _assert_masked(settings, FAKE_KEY)
    assert settings.riot_api_key is not None
    assert settings.riot_api_key.get_secret_value() == FAKE_KEY


def test_database_password_is_masked(db_url) -> None:
    settings = Settings(_env_file=None)

    _assert_masked(settings, FAKE_DB_PASSWORD)
    assert settings.database_url.get_secret_value() == FAKE_DB_URL


def test_missing_database_url_fails_loudly(monkeypatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_api_key_is_optional_until_ingestion(db_url, monkeypatch) -> None:
    monkeypatch.delenv("RIOT_API_KEY", raising=False)

    assert Settings(_env_file=None).riot_api_key is None


def test_env_file_points_at_repo_root() -> None:
    # The repo root is the folder that holds both engine/ and web/.
    assert (REPO_ROOT_ENV_FILE.parent / "engine" / "pyproject.toml").exists()
    assert REPO_ROOT_ENV_FILE.name == ".env"


@pytest.mark.parametrize("scheme", ["postgres://", "postgresql://"])
def test_host_style_database_urls_get_the_psycopg_driver(scheme):
    settings = Settings(database_url=f"{scheme}user:pw@db.example.com/lda?sslmode=require")

    assert settings.database_url.get_secret_value() == (
        "postgresql+psycopg://user:pw@db.example.com/lda?sslmode=require"
    )


def test_database_url_with_a_driver_is_left_alone():
    url = "postgresql+psycopg://lda@127.0.0.1:5432/lda"

    assert Settings(database_url=url).database_url.get_secret_value() == url


def test_neon_pooler_host_is_swapped_for_the_direct_host():
    pooled = "postgresql://u:pw@ep-silent-truth-abc123-pooler.c-11.us-east-1.aws.neon.tech/neondb?sslmode=require"

    url = Settings(database_url=pooled).database_url.get_secret_value()

    assert "-pooler" not in url
    assert url.startswith(
        "postgresql+psycopg://u:pw@ep-silent-truth-abc123.c-11.us-east-1.aws.neon.tech/"
    )


def test_other_hosts_containing_pooler_are_left_alone():
    url = "postgresql+psycopg://u:pw@my-pooler.example.com/lda"

    assert Settings(database_url=url).database_url.get_secret_value() == url
