"""POST /lane-matchups: lane-by-lane advantage callouts for a draft in progress."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from engine.api.lanes import CLEAR_EDGE, MAJOR_EDGE, classify
from engine.api.main import app
from engine.db.models import MatchupStat
from engine.db.session import get_session


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    app.dependency_overrides[get_session] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def add(session: Session, patch: str, role: str, a: int, b: int, games: int, wins: int) -> None:
    # Matchups are stored in both directions: A vs B holds A's wins, B vs A holds B's.
    session.add(
        MatchupStat(patch=patch, role=role, champion_id=a, opponent_id=b, games=games, wins=wins)
    )
    session.add(
        MatchupStat(
            patch=patch, role=role, champion_id=b, opponent_id=a, games=games, wins=games - wins
        )
    )
    session.flush()


def ask(client: TestClient, *lanes: tuple[str, int, int]) -> list[dict]:
    body = {"lanes": [{"role": r, "blue_id": b, "red_id": x} for r, b, x in lanes]}
    response = client.post("/lane-matchups", json=body)
    assert response.status_code == 200
    return response.json()["lanes"]


def test_classify_thresholds() -> None:
    assert classify(0, 0.0) == ("no_data", None)
    assert classify(100, MAJOR_EDGE) == ("major", "blue")
    assert classify(100, -MAJOR_EDGE - 1) == ("major", "red")
    assert classify(100, CLEAR_EDGE) == ("clear", "blue")
    assert classify(100, -CLEAR_EDGE) == ("clear", "red")
    assert classify(100, 0.5) == ("even", None)


def test_a_dominant_lane_is_a_major_advantage_for_blue(client, db_session) -> None:
    add(db_session, "15.24", "top", 1, 2, games=400, wins=260)  # blue champ wins 65%

    [lane] = ask(client, ("top", 1, 2))

    assert lane["games"] == 400
    assert lane["level"] == "major"
    assert lane["favors"] == "blue"
    assert lane["low_data"] is False
    # (260 + 40*0.5) / (400 + 40) = 0.6364: smoothed toward 50% on purpose.
    assert lane["blue_win_rate"] == pytest.approx(280 / 440)
    assert lane["edge"] == pytest.approx((280 / 440 - 0.5) * 100, abs=0.01)


def test_the_same_lane_seen_from_the_other_champion_favors_red(client, db_session) -> None:
    add(db_session, "15.24", "top", 1, 2, games=400, wins=260)

    [lane] = ask(client, ("top", 2, 1))  # blue now has the weaker champion

    assert lane["level"] == "major"
    assert lane["favors"] == "red"
    assert lane["edge"] < 0


def test_patches_are_pooled(client, db_session) -> None:
    add(db_session, "15.23", "middle", 5, 6, games=100, wins=60)
    add(db_session, "15.24", "middle", 5, 6, games=100, wins=60)

    [lane] = ask(client, ("middle", 5, 6))

    assert lane["games"] == 200


def test_a_tiny_sample_never_shouts(client, db_session) -> None:
    add(db_session, "15.24", "bottom", 7, 8, games=3, wins=3)  # a perfect 3-0

    [lane] = ask(client, ("bottom", 7, 8))

    assert lane["low_data"] is True
    assert lane["level"] != "major"  # 3-0 smooths to ~53.5%


def test_unseen_matchup_is_no_data(client) -> None:
    [lane] = ask(client, ("support", 9, 10))

    assert lane["level"] == "no_data"
    assert lane["games"] == 0
    assert lane["blue_win_rate"] == 0.5
    assert lane["low_data"] is True


def test_roles_are_kept_apart(client, db_session) -> None:
    add(db_session, "15.24", "top", 1, 2, games=400, wins=260)

    [lane] = ask(client, ("jungle", 1, 2))

    assert lane["games"] == 0


def test_bad_requests_are_rejected(client) -> None:
    assert (
        client.post(
            "/lane-matchups", json={"lanes": [{"role": "mid", "blue_id": 1, "red_id": 2}]}
        ).status_code
        == 422
    )
    too_many = [{"role": "top", "blue_id": i, "red_id": i + 100} for i in range(6)]
    assert client.post("/lane-matchups", json={"lanes": too_many}).status_code == 422


def test_empty_request_is_fine(client) -> None:
    assert ask(client) == []
