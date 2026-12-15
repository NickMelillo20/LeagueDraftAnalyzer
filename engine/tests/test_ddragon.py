"""Data Dragon sync: parsing (pure), fetching (mocked HTTP), and upserting (real DB)."""

import copy

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.db.models import Champion, Patch
from engine.ingest.ddragon import (
    DDRAGON_BASE_URL,
    champion_image_url,
    fetch_latest_version,
    latest_synced_patch,
    parse_champions,
    sync_champions,
)
from tests.conftest import load_fixture

SAMPLE = load_fixture("ddragon_champion_sample.json")


def fake_ddragon(versions: list[str], champion_file: dict) -> httpx.Client:
    """An httpx client whose 'network' is a function: no real requests are made."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/versions.json":
            return httpx.Response(200, json=versions)
        if request.url.path == f"/cdn/{versions[0]}/data/en_US/champion.json":
            return httpx.Response(200, json=champion_file)
        return httpx.Response(404)

    return httpx.Client(base_url=DDRAGON_BASE_URL, transport=httpx.MockTransport(handler))


# --- parse_champions ---------------------------------------------------------------


def test_parse_uses_numeric_key_as_id_and_keeps_slug_separate() -> None:
    wukong = next(c for c in parse_champions(SAMPLE) if c.name == "Wukong")

    assert wukong.id == 62
    assert wukong.slug == "MonkeyKing"
    assert wukong.image_file == "MonkeyKing.png"
    assert wukong.tags == ["Fighter", "Tank"]


def test_parse_sorts_by_display_name() -> None:
    names = [c.name for c in parse_champions(SAMPLE)]

    assert names == ["Aatrox", "Kog'Maw", "Nunu & Willump", "Wukong"]


def test_parse_rejects_unexpected_format() -> None:
    broken = copy.deepcopy(SAMPLE)
    del broken["data"]["Aatrox"]["key"]

    with pytest.raises(ValidationError):
        parse_champions(broken)


def test_image_url() -> None:
    assert (
        champion_image_url("15.24.1", "Aatrox.png")
        == "https://ddragon.leagueoflegends.com/cdn/15.24.1/img/champion/Aatrox.png"
    )


# --- fetching (mocked network) -----------------------------------------------------


def test_fetch_latest_version_takes_first_entry() -> None:
    client = fake_ddragon(["15.24.1", "15.23.1", "lolpatch_3.7"], SAMPLE)

    assert fetch_latest_version(client) == "15.24.1"


def test_fetch_raises_on_http_error() -> None:
    client = httpx.Client(
        base_url=DDRAGON_BASE_URL,
        transport=httpx.MockTransport(lambda _request: httpx.Response(503)),
    )

    with pytest.raises(httpx.HTTPStatusError):
        fetch_latest_version(client)


# --- sync_champions (real database, rolled back after each test) -------------------


def test_sync_inserts_champions_and_patch(db_session: Session) -> None:
    result = sync_champions(db_session, fake_ddragon(["15.24.1"], SAMPLE))

    assert result.version == "15.24.1"
    assert result.champion_count == 4
    assert db_session.scalar(select(func.count()).select_from(Champion)) == 4
    assert latest_synced_patch(db_session) == "15.24.1"


def test_sync_is_idempotent(db_session: Session) -> None:
    client = fake_ddragon(["15.24.1"], SAMPLE)

    sync_champions(db_session, client)
    sync_champions(db_session, client)

    assert db_session.scalar(select(func.count()).select_from(Champion)) == 4
    assert db_session.scalar(select(func.count()).select_from(Patch)) == 1


def test_new_patch_updates_existing_rows(db_session: Session) -> None:
    # 15.9.1 -> 15.10.1 on purpose: as plain text "15.10.1" < "15.9.1", so this test
    # fails if "newest patch" ever regresses to sorting version strings.
    nine = copy.deepcopy(SAMPLE)
    nine["version"] = "15.9.1"
    sync_champions(db_session, fake_ddragon(["15.9.1"], nine))

    next_patch = copy.deepcopy(SAMPLE)
    next_patch["version"] = "15.10.1"
    next_patch["data"]["Aatrox"]["title"] = "the Darkin Blade (updated)"
    sync_champions(db_session, fake_ddragon(["15.10.1"], next_patch))

    aatrox = db_session.get(Champion, 266)
    assert aatrox is not None
    db_session.refresh(aatrox)
    assert aatrox.title == "the Darkin Blade (updated)"
    assert aatrox.patch == "15.10.1"
    assert latest_synced_patch(db_session) == "15.10.1"
    assert db_session.scalar(select(func.count()).select_from(Champion)) == 4


# --- command-line entry point ------------------------------------------------------


class _NoopSession:
    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None


def test_main_reports_unreachable_ddragon_without_traceback(monkeypatch, caplog) -> None:
    import engine.db.session as session_module
    from engine.ingest import ddragon

    monkeypatch.setattr(session_module, "get_session_factory", lambda: _NoopSession)

    def offline(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network")

    exit_code = ddragon.main(
        client_factory=lambda: httpx.Client(
            base_url=DDRAGON_BASE_URL, transport=httpx.MockTransport(offline)
        )
    )

    assert exit_code == 1
    assert "Could not reach Data Dragon" in caplog.text
