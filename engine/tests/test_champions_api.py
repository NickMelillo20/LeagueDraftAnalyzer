"""GET /champions, tested against a real (rolled-back) database session."""

from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from engine.api.main import app
from engine.db.models import ChampionRoleStat
from engine.db.session import get_session
from engine.ingest.ddragon import DDRAGON_BASE_URL, sync_champions
from tests.conftest import load_fixture


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    app.dependency_overrides[get_session] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_empty_before_first_sync(client: TestClient) -> None:
    response = client.get("/champions")

    assert response.status_code == 200
    assert response.json() == {"patch": None, "champions": [], "role_games_patch": None}


def test_lists_champions_sorted_with_image_urls(client: TestClient, db_session: Session) -> None:
    sample = load_fixture("ddragon_champion_sample.json")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/versions.json":
            return httpx.Response(200, json=["15.24.1"])
        return httpx.Response(200, json=sample)

    sync_champions(
        db_session,
        httpx.Client(base_url=DDRAGON_BASE_URL, transport=httpx.MockTransport(handler)),
    )

    body = client.get("/champions").json()

    assert body["patch"] == "15.24.1"
    assert [c["name"] for c in body["champions"]] == [
        "Aatrox",
        "Kog'Maw",
        "Nunu & Willump",
        "Wukong",
    ]
    wukong = body["champions"][3]
    assert wukong == {
        "id": 62,
        "slug": "MonkeyKing",
        "name": "Wukong",
        "title": "the Monkey King",
        "tags": ["Fighter", "Tank"],
        "image_url": "https://ddragon.leagueoflegends.com/cdn/15.24.1/img/champion/MonkeyKing.png",
        "role_games": {},
    }


# ---- role_games: which lanes each champion is played in (from match stats) ----------


def _sync(db_session: Session) -> None:
    sample = load_fixture("ddragon_champion_sample.json")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/versions.json":
            return httpx.Response(200, json=["15.24.1"])
        return httpx.Response(200, json=sample)

    sync_champions(
        db_session,
        httpx.Client(base_url=DDRAGON_BASE_URL, transport=httpx.MockTransport(handler)),
    )


def test_role_games_is_empty_when_there_are_no_stats(
    client: TestClient, db_session: Session
) -> None:
    _sync(db_session)

    body = client.get("/champions").json()

    assert body["role_games_patch"] is None
    assert all(champion["role_games"] == {} for champion in body["champions"])


def test_role_games_counts_games_per_lane(client: TestClient, db_session: Session) -> None:
    _sync(db_session)
    db_session.add_all(
        [
            ChampionRoleStat(patch="15.24", champion_id=62, role="jungle", games=80, wins=40),
            ChampionRoleStat(patch="15.24", champion_id=62, role="top", games=20, wins=9),
            ChampionRoleStat(patch="15.24", champion_id=266, role="top", games=50, wins=25),
        ]
    )
    db_session.flush()

    body = client.get("/champions").json()
    by_id = {champion["id"]: champion for champion in body["champions"]}

    assert body["role_games_patch"] == "15.24"
    assert by_id[62]["role_games"] == {"jungle": 80, "top": 20}
    assert by_id[266]["role_games"] == {"top": 50}


def test_champion_without_stats_gets_an_empty_dict(client: TestClient, db_session: Session) -> None:
    _sync(db_session)
    db_session.add(ChampionRoleStat(patch="15.24", champion_id=62, role="top", games=5, wins=2))
    db_session.flush()

    by_id = {c["id"]: c for c in client.get("/champions").json()["champions"]}

    assert by_id[62]["role_games"] == {"top": 5}
    # Every other champion in the sample has no stats at all.
    assert all(c["role_games"] == {} for cid, c in by_id.items() if cid != 62)


def test_role_games_uses_the_newest_patch_numerically(
    client: TestClient, db_session: Session
) -> None:
    _sync(db_session)
    db_session.add_all(
        [
            # "15.9" sorts after "15.10" as text, but 15.10 is the newer patch.
            ChampionRoleStat(patch="15.9", champion_id=62, role="top", games=999, wins=500),
            ChampionRoleStat(patch="15.10", champion_id=62, role="jungle", games=7, wins=3),
        ]
    )
    db_session.flush()

    body = client.get("/champions").json()
    wukong = next(c for c in body["champions"] if c["id"] == 62)

    assert body["role_games_patch"] == "15.10"
    assert wukong["role_games"] == {"jungle": 7}
