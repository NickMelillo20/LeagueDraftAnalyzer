"""POST /recommend against a real (rolled-back) database session."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from engine.api.main import app
from engine.db.models import Champion, Patch
from engine.db.session import get_session
from engine.stats.aggregate import rebuild_all
from tests.stats_helpers import add_match

# Blue always wins with these ten champions, in role order top..support.
BLUE = [1, 2, 3, 4, 5]
RED = [11, 12, 13, 14, 15]
# A second mid laner for blue, who loses to the same red mid every time.
BLUE_ALT_MID = [1, 2, 6, 4, 5]


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    app.dependency_overrides[get_session] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def body(**overrides) -> dict:
    request = {
        "side": "blue",
        "role": "middle",
        "blue": {"picks": [], "bans": []},
        "red": {"picks": [], "bans": []},
    }
    request.update(overrides)
    return request


@pytest.fixture
def seeded(db_session: Session) -> None:
    db_session.add(Patch(version="15.24.1"))
    db_session.flush()
    for champion_id, name in {3: "Lux", 6: "Zed", 13: "Yasuo"}.items():
        db_session.add(
            Champion(
                id=champion_id,
                slug=name,
                name=name,
                title=name,
                tags=["Mage"],
                image_file=f"{name}.png",
                patch="15.24.1",
            )
        )
    for i in range(25):
        add_match(db_session, f"a{i}", "15.24", BLUE, RED, "blue", minutes=i)
    for i in range(25):
        add_match(db_session, f"b{i}", "15.24", BLUE_ALT_MID, RED, "red", minutes=100 + i)
    rebuild_all(db_session)
    db_session.flush()


def test_happy_path_ranks_the_winning_mid_first_with_explanations(
    client: TestClient, seeded: None
) -> None:
    response = client.post(
        "/recommend",
        json=body(
            red={"picks": [{"champion_id": 13, "role": "middle"}], "bans": []},
            blue={"picks": [{"champion_id": 1, "role": "top"}], "bans": []},
        ),
    )

    assert response.status_code == 200
    data = response.json()
    assert data["patch"] == "15.24"
    assert data["side"] == "blue" and data["role"] == "middle"
    # Lux (3) won every game vs Yasuo (13); Zed (6) lost every one.
    assert [c["champion_id"] for c in data["candidates"]] == [3, 6]
    assert data["candidates"][0]["score"] > data["candidates"][1]["score"]
    lux = data["candidates"][0]
    kinds = {f["kind"] for f in lux["factors"]}
    assert kinds == {"role", "matchup", "synergy"}
    assert "vs Yasuo" in lux["summary"]
    assert 0.0 < lux["win_rate"] < 1.0
    assert set(lux["factors"][0]) == {
        "kind",
        "label",
        "value",
        "games",
        "edge",
        "low_data",
        "detail",
    }


def test_banned_and_picked_champions_are_not_suggested(client: TestClient, seeded: None) -> None:
    response = client.post(
        "/recommend", json=body(red={"picks": [], "bans": [3]}, blue={"picks": [], "bans": []})
    )

    # Lux is banned, so the red mid (a coin flip over 50 games) outranks Zed, who lost 25 of 25.
    assert [c["champion_id"] for c in response.json()["candidates"]] == [13, 6]


def test_works_from_the_red_side(client: TestClient, seeded: None) -> None:
    response = client.post(
        "/recommend",
        json=body(
            side="red",
            blue={"picks": [{"champion_id": 3, "role": "middle"}], "bans": []},
        ),
    )

    assert response.status_code == 200
    data = response.json()
    assert data["side"] == "red"
    # Yasuo (13) lost all 25 games against Lux, so the enemy mid hurts him; Zed has no
    # recorded games against Lux and is ranked on his role record alone.
    assert [c["champion_id"] for c in data["candidates"]] == [6, 13]
    yasuo = data["candidates"][1]
    assert any(f["kind"] == "matchup" and f["label"] == "vs Lux" for f in yasuo["factors"])


def test_unknown_patch_is_404(client: TestClient, seeded: None) -> None:
    response = client.post("/recommend", json=body(patch="1.1"))

    assert response.status_code == 404


def test_explicit_patch_is_used(client: TestClient, seeded: None) -> None:
    response = client.post("/recommend", json=body(patch="15.24"))

    assert response.status_code == 200 and response.json()["patch"] == "15.24"


@pytest.mark.parametrize(
    "overrides",
    [
        {"side": "green"},
        {"role": "adc"},
        {"limit": 0},
        {"limit": 11},
        {"blue": {"picks": [{"champion_id": 1, "role": "carry"}], "bans": []}},
        # The same champion twice, across picks and bans of both teams.
        {
            "blue": {"picks": [{"champion_id": 1}], "bans": []},
            "red": {"picks": [], "bans": [1]},
        },
        {"blue": {"picks": [], "bans": [5, 5]}},
    ],
)
def test_bad_requests_are_422(client: TestClient, seeded: None, overrides: dict) -> None:
    assert client.post("/recommend", json=body(**overrides)).status_code == 422


def test_role_taken_on_your_side_is_a_warning_not_an_error(
    client: TestClient, seeded: None
) -> None:
    response = client.post(
        "/recommend",
        json=body(blue={"picks": [{"champion_id": 3, "role": "middle"}], "bans": []}),
    )

    assert response.status_code == 200
    assert any("already taken" in w for w in response.json()["warnings"])


def test_pick_without_a_role_is_accepted_and_contributes_nothing(
    client: TestClient, seeded: None
) -> None:
    response = client.post(
        "/recommend",
        json=body(
            blue={"picks": [{"champion_id": 1}], "bans": []},
            red={"picks": [{"champion_id": 13}], "bans": []},
        ),
    )

    assert response.status_code == 200
    kinds = {f["kind"] for c in response.json()["candidates"] for f in c["factors"]}
    assert kinds == {"role"}


def test_empty_stats_returns_a_helpful_warning(client: TestClient) -> None:
    response = client.post("/recommend", json=body())

    assert response.status_code == 200
    data = response.json()
    assert data["patch"] is None and data["candidates"] == [] and data["avoid"] == []
    assert any("python -m engine.stats rebuild" in w for w in data["warnings"])
