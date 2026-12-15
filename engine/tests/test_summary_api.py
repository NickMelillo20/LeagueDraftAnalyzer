"""GET /data-summary: what the page header shows about the data behind the numbers."""

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from engine.api.main import app
from engine.db.models import Match, Player
from engine.db.session import get_session
from tests.stats_helpers import BLUE, RED, add_match


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    app.dependency_overrides[get_session] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def player(puuid: str, tier: str) -> Player:
    return Player(
        puuid=puuid,
        tier=tier,
        division="I",
        league_points=10,
        wins=1,
        losses=1,
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_empty_database(client: TestClient) -> None:
    body = client.get("/data-summary").json()

    assert body["matches"] == 0
    assert body["players"] == 0
    assert body["lowest_tier"] is None
    assert body["newest_patch"] is None
    assert body["first_game"] is None


def test_counts_only_ranked_na_matches_and_reports_the_rest(
    client: TestClient, db_session: Session
) -> None:
    add_match(db_session, "a", "15.9", BLUE, RED, "blue", minutes=0)
    add_match(db_session, "b", "15.10", BLUE, RED, "red", minutes=5)
    add_match(db_session, "c", "15.10", BLUE, RED, "blue", minutes=9)
    add_match(db_session, "aram", "15.10", BLUE, RED, "blue", minutes=10)
    add_match(db_session, "br", "15.10", BLUE, RED, "blue", minutes=11, region_prefix="BR1_")
    db_session.get(Match, "NA1_aram").queue_id = 450
    db_session.add_all(
        [player("p1", "CHALLENGER"), player("p2", "EMERALD"), player("p3", "DIAMOND")]
    )
    db_session.flush()

    body = client.get("/data-summary").json()

    assert body["matches"] == 3
    assert body["ignored_matches"] == 2
    assert body["players"] == 3
    assert body["lowest_tier"] == "Emerald"
    assert body["patches"] == 2
    assert body["newest_patch"] == "15.10"  # numeric order: 15.10 is newer than 15.9
    assert body["newest_patch_matches"] == 2
    assert body["first_game"] < body["last_game"]
