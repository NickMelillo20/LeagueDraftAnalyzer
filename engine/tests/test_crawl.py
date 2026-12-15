"""The crawl jobs and CLI, run against a fake Riot client and the test database."""

import asyncio
import copy
from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Connection, select
from sqlalchemy.orm import Session

from engine.config import Settings
from engine.db import repository
from engine.db.models import Match, MatchQueue, Player
from engine.ingest import crawl
from engine.riot.errors import InvalidApiKey, NotFound, RiotError

from .conftest import load_fixture

SECRET = "RGAPI-super-secret-key-1234"


# ---- Fakes and fixtures ------------------------------------------------------------


def entry(puuid: str, rank: str = "I", lp: int = 50) -> dict:
    return {"puuid": puuid, "rank": rank, "leaguePoints": lp, "wins": 10, "losses": 8}


def raw_match(match_id: str, **info_changes) -> dict:
    raw = copy.deepcopy(load_fixture("riot_match_sample.json"))
    raw["metadata"]["matchId"] = match_id
    raw["info"].update(info_changes)
    return raw


class FakeRiotClient:
    """Answers from dictionaries. A value that is an Exception is raised instead."""

    def __init__(self) -> None:
        self.apex: dict[str, list[dict]] = {}
        self.ladder: dict[tuple[str, str], list[list[dict]]] = {}  # pages per (tier, division)
        self.ids: dict[str, list[str] | Exception] = {}
        self.matches: dict[str, dict | Exception] = {}
        self.calls: list[tuple] = []

    async def apex_league(self, tier: str) -> list[dict]:
        self.calls.append(("apex", tier))
        return self.apex.get(tier, [])

    async def league_entries(self, tier: str, division: str, page: int = 1) -> list[dict]:
        self.calls.append(("league", tier, division, page))
        pages = self.ladder.get((tier, division), [])
        return pages[page - 1] if page <= len(pages) else []

    async def match_ids(self, puuid: str, **kwargs) -> list[str]:
        self.calls.append(("ids", puuid, kwargs))
        value = self.ids.get(puuid, [])
        if isinstance(value, Exception):
            raise value
        return value

    async def match(self, match_id: str) -> dict:
        self.calls.append(("match", match_id))
        value = self.matches[match_id]
        if isinstance(value, Exception):
            raise value
        return value


@pytest.fixture
def session_factory(db_connection: Connection) -> Iterator[Callable[[], Session]]:
    """Sessions that really commit (to a savepoint); everything rolls back afterwards."""
    transaction = db_connection.begin()

    def factory() -> Session:
        return Session(bind=db_connection, join_transaction_mode="create_savepoint")

    yield factory
    transaction.rollback()


def run(coroutine):
    return asyncio.run(coroutine)


def count(factory, model) -> int:
    with factory() as session:
        return len(session.scalars(select(model)).all())


def queue_states(factory) -> dict[str, tuple[str, str | None]]:
    with factory() as session:
        rows = session.scalars(select(MatchQueue)).all()
        return {row.match_id: (row.state, row.skip_reason) for row in rows}


# ---- discover_players --------------------------------------------------------------


def test_discover_players_walks_apex_then_diamond_then_emerald(session_factory):
    client = FakeRiotClient()
    client.apex = {
        "CHALLENGER": [entry("c1")],
        "GRANDMASTER": [entry("g1")],
        "MASTER": [entry("m1")],
    }
    client.ladder[("DIAMOND", "I")] = [[entry("d1", "I")]]
    client.ladder[("EMERALD", "IV")] = [[entry("e1", "IV")]]

    result = run(
        crawl.discover_players(client, session_factory, min_tier="EMERALD", max_players=100)
    )

    assert result.players == 5
    with session_factory() as session:
        players = {p.puuid: p for p in session.scalars(select(Player))}
    assert set(players) == {"c1", "g1", "m1", "d1", "e1"}
    assert players["c1"].tier == "CHALLENGER" and players["c1"].division == "I"
    assert players["e1"].tier == "EMERALD" and players["e1"].division == "IV"


def test_discover_players_stops_at_min_tier(session_factory):
    client = FakeRiotClient()
    client.ladder[("DIAMOND", "II")] = [[entry("d2", "II")]]
    client.ladder[("EMERALD", "I")] = [[entry("e1", "I")]]

    run(crawl.discover_players(client, session_factory, min_tier="DIAMOND", max_players=100))

    assert {call[1] for call in client.calls if call[0] == "league"} == {"DIAMOND"}
    assert count(session_factory, Player) == 1


def test_discover_players_rejects_unknown_tier(session_factory):
    with pytest.raises(ValueError, match="min_tier"):
        run(
            crawl.discover_players(
                FakeRiotClient(), session_factory, min_tier="WOOD", max_players=5
            )
        )


def test_discover_players_respects_the_cap(session_factory):
    client = FakeRiotClient()
    client.apex = {"CHALLENGER": [entry(f"c{i}") for i in range(10)]}
    client.ladder[("DIAMOND", "I")] = [[entry("d1")]]

    result = run(crawl.discover_players(client, session_factory, min_tier="EMERALD", max_players=4))

    # Challenger is held to its share (1 of 4) instead of taking the whole budget.
    assert result.players == 2  # 1 Challenger + the single Diamond player
    assert count(session_factory, Player) == 2


def test_discover_players_spreads_the_budget_so_emerald_is_reached(session_factory):
    """A top-down walk would spend all 10 on Master and never reach Emerald."""
    client = FakeRiotClient()
    client.apex = {"MASTER": [entry(f"m{i}") for i in range(50)]}
    client.ladder[("EMERALD", "I")] = [[entry(f"e{i}") for i in range(50)]]

    result = run(
        crawl.discover_players(client, session_factory, min_tier="EMERALD", max_players=10)
    )

    with session_factory() as session:
        tiers = [p.tier for p in session.scalars(select(Player))]
    assert result.players == 10
    assert tiers.count("MASTER") == 4 and tiers.count("EMERALD") == 6


def test_discover_players_gives_unused_share_to_lower_tiers(session_factory):
    client = FakeRiotClient()
    client.apex = {"CHALLENGER": [entry("c1")]}  # far fewer than its share
    client.ladder[("EMERALD", "I")] = [[entry(f"e{i}") for i in range(50)]]

    result = run(
        crawl.discover_players(client, session_factory, min_tier="EMERALD", max_players=20)
    )

    assert result.players == 20


def test_discover_players_pages_until_empty(session_factory):
    client = FakeRiotClient()
    client.ladder[("EMERALD", "I")] = [[entry("e1")], [entry("e2")]]

    run(crawl.discover_players(client, session_factory, min_tier="EMERALD", max_players=100))

    assert count(session_factory, Player) == 2
    assert ("league", "EMERALD", "I", 3) in client.calls  # the empty page that ends the loop


def test_discover_players_is_idempotent_and_refreshes_lp(session_factory):
    client = FakeRiotClient()
    client.ladder[("EMERALD", "I")] = [[entry("e1", lp=10)]]
    run(crawl.discover_players(client, session_factory, min_tier="EMERALD", max_players=100))
    client.ladder[("EMERALD", "I")] = [[entry("e1", lp=77)]]
    run(crawl.discover_players(client, session_factory, min_tier="EMERALD", max_players=100))

    with session_factory() as session:
        players = session.scalars(select(Player)).all()
    assert [(p.puuid, p.league_points) for p in players] == [("e1", 77)]


def test_discover_players_skips_entries_without_puuid(session_factory):
    client = FakeRiotClient()
    client.ladder[("EMERALD", "I")] = [[{"rank": "I", "leaguePoints": 5}, entry("e1")]]

    result = run(crawl.discover_players(client, session_factory, min_tier="EMERALD", max_players=9))

    assert result.players == 1


def test_discover_players_aborts_on_invalid_key(session_factory):
    class Rejecting(FakeRiotClient):
        async def apex_league(self, tier: str) -> list[dict]:
            raise InvalidApiKey("key expired")

    result = run(
        crawl.discover_players(Rejecting(), session_factory, min_tier="EMERALD", max_players=9)
    )

    assert result.aborted == "key expired"


def test_discover_players_stops_cleanly_on_a_network_error(session_factory):
    class Offline(FakeRiotClient):
        async def apex_league(self, tier: str) -> list[dict]:
            raise RiotError("Network error calling Riot (ConnectError)")

    result = run(
        crawl.discover_players(Offline(), session_factory, min_tier="EMERALD", max_players=9)
    )

    assert result.aborted == "Network error calling Riot (ConnectError)"


# ---- discover_matches --------------------------------------------------------------


def seed_players(factory, *puuids: str) -> None:
    with factory() as session:
        repository.upsert_players(
            session,
            [
                {
                    "puuid": puuid,
                    "tier": "EMERALD",
                    "division": "I",
                    "league_points": 1,
                    "wins": 1,
                    "losses": 1,
                    "updated_at": datetime.now(UTC),
                }
                for puuid in puuids
            ],
        )
        session.commit()


def test_discover_matches_queues_new_ids_once(session_factory):
    seed_players(session_factory, "p1", "p2")
    client = FakeRiotClient()
    client.ids = {"p1": ["NA1_1", "NA1_2"], "p2": ["NA1_2", "NA1_3"]}  # NA1_2 shared

    result = run(crawl.discover_matches(client, session_factory, max_players=10))

    assert result.players_crawled == 2
    assert result.new_matches == 3
    assert set(queue_states(session_factory)) == {"NA1_1", "NA1_2", "NA1_3"}


def test_discover_matches_is_resumable(session_factory):
    seed_players(session_factory, "p1", "p2")
    client = FakeRiotClient()
    client.ids = {"p1": ["NA1_1"], "p2": ["NA1_2"]}

    run(crawl.discover_matches(client, session_factory, max_players=1))
    assert count(session_factory, MatchQueue) == 1
    first_calls = len(client.calls)

    run(crawl.discover_matches(client, session_factory, max_players=1))
    # The second run only looks up the player that was not done yet.
    assert [c[1] for c in client.calls[first_calls:]] == ["p2"]
    assert count(session_factory, MatchQueue) == 2

    again = len(client.calls)
    run(crawl.discover_matches(client, session_factory, max_players=5))
    assert len(client.calls) - again == 2  # both are due again once everyone has been crawled


def test_discover_matches_passes_count_and_since(session_factory):
    seed_players(session_factory, "p1")
    client = FakeRiotClient()
    since = datetime(2026, 12, 1, tzinfo=UTC)

    run(crawl.discover_matches(client, session_factory, max_players=1, per_player=7, since=since))

    (_, _, kwargs) = client.calls[0]
    assert kwargs == {"start_time": int(since.timestamp()), "count": 7}


def test_discover_matches_error_leaves_player_due(session_factory):
    seed_players(session_factory, "p1", "p2")
    client = FakeRiotClient()
    client.ids = {"p1": RiotError("server error"), "p2": ["NA1_9"]}

    result = run(crawl.discover_matches(client, session_factory, max_players=10))

    assert (result.errors, result.players_crawled, result.new_matches) == (1, 1, 1)
    with session_factory() as session:
        assert repository.players_to_crawl(session, 10)[0] == "p1"  # still never crawled


def test_discover_matches_not_found_marks_player_done(session_factory):
    seed_players(session_factory, "p1")
    client = FakeRiotClient()
    client.ids = {"p1": NotFound("gone")}

    result = run(crawl.discover_matches(client, session_factory, max_players=10))

    assert result.players_crawled == 1 and result.errors == 0


def test_discover_matches_aborts_on_invalid_key(session_factory):
    seed_players(session_factory, "p1", "p2")
    client = FakeRiotClient()
    client.ids = {"p1": InvalidApiKey("bad key"), "p2": ["NA1_1"]}

    result = run(crawl.discover_matches(client, session_factory, max_players=10))

    assert result.aborted == "bad key"
    assert count(session_factory, MatchQueue) == 0


# ---- fetch_matches -----------------------------------------------------------------


def enqueue(factory, *ids: str) -> None:
    with factory() as session:
        repository.enqueue_match_ids(session, ids)
        session.commit()


def test_fetch_saves_a_valid_match(session_factory):
    enqueue(session_factory, "NA1_1")
    client = FakeRiotClient()
    client.matches["NA1_1"] = raw_match("NA1_1")

    result = run(crawl.fetch_matches(client, session_factory, max_matches=10))

    assert (result.saved, result.skipped, result.errors) == (1, 0, 0)
    assert count(session_factory, Match) == 1
    assert queue_states(session_factory)["NA1_1"] == ("done", None)


def test_fetch_skips_a_remake_with_its_reason(session_factory):
    enqueue(session_factory, "NA1_2")
    client = FakeRiotClient()
    client.matches["NA1_2"] = raw_match("NA1_2", gameDuration=200)

    result = run(crawl.fetch_matches(client, session_factory, max_matches=10))

    assert result.skipped == 1
    assert count(session_factory, Match) == 0
    assert queue_states(session_factory)["NA1_2"] == ("skipped", "remake or early surrender")


def test_fetch_marks_not_found_as_skipped(session_factory):
    enqueue(session_factory, "NA1_3")
    client = FakeRiotClient()
    client.matches["NA1_3"] = NotFound("deleted")

    run(crawl.fetch_matches(client, session_factory, max_matches=10))

    assert queue_states(session_factory)["NA1_3"] == ("skipped", "not_found")


def test_fetch_leaves_other_errors_pending_and_continues(session_factory):
    enqueue(session_factory, "NA1_4", "NA1_5")
    client = FakeRiotClient()
    client.matches["NA1_4"] = RiotError("HTTP 500")
    client.matches["NA1_5"] = raw_match("NA1_5")

    result = run(crawl.fetch_matches(client, session_factory, max_matches=10))

    assert (result.saved, result.errors) == (1, 1)
    states = queue_states(session_factory)
    assert states["NA1_4"][0] == "pending"
    assert states["NA1_5"][0] == "done"


def test_fetch_aborts_on_invalid_key_and_keeps_the_rest_pending(session_factory):
    enqueue(session_factory, "NA1_6", "NA1_7")
    client = FakeRiotClient()
    client.matches["NA1_6"] = InvalidApiKey("expired")
    client.matches["NA1_7"] = raw_match("NA1_7")

    result = run(crawl.fetch_matches(client, session_factory, max_matches=10))

    assert result.aborted == "expired"
    assert ("match", "NA1_7") not in client.calls
    assert {state for state, _ in queue_states(session_factory).values()} == {"pending"}


def test_fetch_respects_max_matches(session_factory):
    enqueue(session_factory, "NA1_1", "NA1_2", "NA1_3")
    client = FakeRiotClient()
    client.matches = {f"NA1_{i}": raw_match(f"NA1_{i}") for i in (1, 2, 3)}

    result = run(crawl.fetch_matches(client, session_factory, max_matches=2))

    assert result.saved == 2


def test_fetch_is_resumable_and_does_no_duplicate_work(session_factory):
    enqueue(session_factory, "NA1_1", "NA1_2")
    client = FakeRiotClient()
    client.matches = {"NA1_1": raw_match("NA1_1"), "NA1_2": raw_match("NA1_2")}

    run(crawl.fetch_matches(client, session_factory, max_matches=1))
    run(crawl.fetch_matches(client, session_factory, max_matches=10))
    second = run(crawl.fetch_matches(client, session_factory, max_matches=10))

    assert second.saved == 0
    downloads = [call for call in client.calls if call[0] == "match"]
    assert sorted(downloads) == [("match", "NA1_1"), ("match", "NA1_2")]  # each exactly once
    assert count(session_factory, Match) == 2


# ---- Command line ------------------------------------------------------------------


@pytest.fixture
def no_key(monkeypatch):
    settings = Settings(database_url="postgresql+psycopg://u:p@127.0.0.1/x", riot_api_key=None)
    monkeypatch.setattr(crawl, "get_settings", lambda: settings)


def test_cli_without_key_exits_2_with_a_friendly_message(no_key, session_factory, capsys):
    code = crawl.main(["players"], session_factory=session_factory)

    out = capsys.readouterr().out
    assert code == 2
    assert "developer.riotgames.com" in out and ".env" in out and "24 hours" in out


def test_cli_treats_an_empty_key_as_missing(monkeypatch, session_factory, capsys):
    settings = Settings(database_url="postgresql+psycopg://u:p@127.0.0.1/x", riot_api_key="")
    monkeypatch.setattr(crawl, "get_settings", lambda: settings)

    assert crawl.main(["fetch"], session_factory=session_factory) == 2
    assert "RIOT_API_KEY is not set" in capsys.readouterr().out


def test_cli_never_prints_the_key(monkeypatch, session_factory, capsys, caplog):
    settings = Settings(database_url="postgresql+psycopg://u:p@127.0.0.1/x", riot_api_key=SECRET)
    monkeypatch.setattr(crawl, "get_settings", lambda: settings)
    client = FakeRiotClient()

    code = crawl.main(["players"], client_factory=lambda: client, session_factory=session_factory)

    assert code == 0
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err + caplog.text
    assert SECRET not in repr(settings) and SECRET not in str(settings)


def test_cli_status_works_without_a_key(no_key, session_factory, capsys):
    seed_players(session_factory, "p1")

    code = crawl.main(["status"], session_factory=session_factory)

    out = capsys.readouterr().out
    assert code == 0
    assert "1 stored" in out and "0 pending" in out


def test_cli_run_goes_through_all_three_steps(monkeypatch, session_factory):
    settings = Settings(
        database_url="postgresql+psycopg://u:p@127.0.0.1/x", riot_api_key=SECRET, min_tier="EMERALD"
    )
    monkeypatch.setattr(crawl, "get_settings", lambda: settings)
    client = FakeRiotClient()
    client.ladder[("EMERALD", "I")] = [[entry("e1")]]
    client.ids = {"e1": ["NA1_1"]}
    client.matches = {"NA1_1": raw_match("NA1_1")}

    code = crawl.main(["run"], client_factory=lambda: client, session_factory=session_factory)

    assert code == 0
    assert count(session_factory, Match) == 1


def test_cli_reports_an_invalid_key_and_exits_1(monkeypatch, session_factory, capsys):
    settings = Settings(
        database_url="postgresql+psycopg://u:p@127.0.0.1/x", riot_api_key=SECRET, min_tier="EMERALD"
    )
    monkeypatch.setattr(crawl, "get_settings", lambda: settings)

    class Rejecting(FakeRiotClient):
        async def apex_league(self, tier: str) -> list[dict]:
            raise InvalidApiKey("Riot rejected the API key")

    code = crawl.main(["run"], client_factory=Rejecting, session_factory=session_factory)

    out = capsys.readouterr().out
    assert code == 1
    assert "Riot rejected the API key" in out and "Progress is saved" in out


def test_cli_ctrl_c_prints_a_calm_message(monkeypatch, session_factory, capsys):
    settings = Settings(
        database_url="postgresql+psycopg://u:p@127.0.0.1/x", riot_api_key=SECRET, min_tier="EMERALD"
    )
    monkeypatch.setattr(crawl, "get_settings", lambda: settings)

    def interrupted(coroutine):
        coroutine.close()
        raise KeyboardInterrupt

    monkeypatch.setattr(crawl.asyncio, "run", interrupted)

    code = crawl.main(["fetch"], client_factory=FakeRiotClient, session_factory=session_factory)

    assert code == 130
    assert "Progress is saved; run again to continue." in capsys.readouterr().out


def test_fetch_downloads_concurrently_and_handles_mixed_outcomes(session_factory):
    ids = [f"NA1_{n}" for n in range(1, 8)]
    enqueue(session_factory, *ids)
    client = FakeRiotClient()
    for match_id in ids[:5]:
        client.matches[match_id] = raw_match(match_id)
    client.matches["NA1_6"] = RiotError("boom")  # stays pending for the next run
    client.matches["NA1_7"] = NotFound("gone")

    result = run(crawl.fetch_matches(client, session_factory, max_matches=10, concurrency=4))

    assert result.saved == 5
    assert result.errors == 1
    assert result.skipped == 1
    states = queue_states(session_factory)
    assert states["NA1_6"][0] == "pending"
    assert states["NA1_7"] == ("skipped", "not_found")


def test_concurrent_fetch_stops_on_an_invalid_key(session_factory):
    enqueue(session_factory, "NA1_1", "NA1_2", "NA1_3", "NA1_4")
    client = FakeRiotClient()
    client.matches["NA1_1"] = InvalidApiKey("bad key")
    for match_id in ("NA1_2", "NA1_3", "NA1_4"):
        client.matches[match_id] = raw_match(match_id)

    result = run(crawl.fetch_matches(client, session_factory, max_matches=10, concurrency=2))

    assert result.aborted
    assert queue_states(session_factory)["NA1_3"][0] == "pending"  # next chunk never started
