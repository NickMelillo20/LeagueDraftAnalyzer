import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from engine.riot.parse import ParsedMatch, SkipMatch, parse_match

FIXTURE = Path(__file__).parent / "fixtures" / "riot_match_sample.json"


@pytest.fixture
def raw() -> dict:
    return json.loads(FIXTURE.read_text())


def skip_reason(raw: dict) -> str:
    with pytest.raises(SkipMatch) as info:
        parse_match(raw)
    return info.value.reason


def test_happy_path(raw):
    match = parse_match(raw)
    assert isinstance(match, ParsedMatch)
    assert match.match_id == "NA1_5000000001"
    assert match.patch == "15.24"
    assert match.queue_id == 420
    assert match.duration_seconds == 1843
    assert match.winning_team == "blue"
    assert match.game_creation == datetime.fromtimestamp(1765000000, tz=UTC)
    assert match.game_creation.tzinfo is not None
    assert len(match.participants) == 10


def test_participants_are_mapped_to_teams_and_roles(raw):
    match = parse_match(raw)
    blue = {p.role: p for p in match.participants if p.team == "blue"}
    red = {p.role: p for p in match.participants if p.team == "red"}
    assert set(blue) == set(red) == {"top", "jungle", "middle", "bottom", "support"}
    assert blue["support"].champion_id == 412  # UTILITY -> support
    assert blue["middle"].champion_id == 103
    assert all(p.win for p in blue.values())
    assert not any(p.win for p in red.values())
    assert blue["top"].puuid == "puuid-01"


def test_bans_drop_skipped_ones_and_keep_the_pick_turn(raw):
    match = parse_match(raw)
    assert len(match.bans) == 9  # one blue ban was -1
    assert all(b.champion_id > 0 for b in match.bans)
    first = next(b for b in match.bans if b.pick_turn == 1)
    assert (first.team, first.champion_id) == ("blue", 157)
    assert {b.pick_turn for b in match.bans if b.team == "red"} == {2, 4, 6, 8, 10}


def test_red_win(raw):
    raw["info"]["teams"][0]["win"] = False
    raw["info"]["teams"][1]["win"] = True
    assert parse_match(raw).winning_team == "red"


def test_wrong_queue_is_skipped(raw):
    raw["info"]["queueId"] = 440
    assert "queue 440" in skip_reason(raw)


def test_early_surrender_is_skipped(raw):
    raw["info"]["gameEndedInEarlySurrender"] = True
    assert skip_reason(raw) == "remake or early surrender"


def test_participant_level_remake_flag_is_skipped(raw):
    raw["info"]["participants"][3]["gameEndedInEarlySurrender"] = True
    assert skip_reason(raw) == "remake or early surrender"


def test_short_game_is_skipped(raw):
    raw["info"]["gameDuration"] = 299
    assert skip_reason(raw) == "remake or early surrender"


def test_exactly_five_minutes_is_kept(raw):
    raw["info"]["gameDuration"] = 300
    assert parse_match(raw).duration_seconds == 300


def test_wrong_participant_count_is_skipped(raw):
    del raw["info"]["participants"][9]
    assert "expected 10 participants" in skip_reason(raw)


@pytest.mark.parametrize("bad", ["", "Invalid", "NONE"])
def test_bad_team_position_is_skipped(raw, bad):
    raw["info"]["participants"][2]["teamPosition"] = bad
    assert skip_reason(raw) == "participant without a valid team or role"


def test_missing_team_position_key_is_skipped(raw):
    del raw["info"]["participants"][2]["teamPosition"]
    assert skip_reason(raw) == "participant without a valid team or role"


def test_duplicate_role_on_a_team_is_skipped(raw):
    raw["info"]["participants"][1]["teamPosition"] = "TOP"  # blue now has two tops, no jungle
    assert "blue team" in skip_reason(raw)


def test_unknown_team_id_is_skipped(raw):
    raw["info"]["participants"][0]["teamId"] = 300
    assert skip_reason(raw) == "participant without a valid team or role"


def test_unbalanced_teams_are_skipped(raw):
    # Move one red player to blue: 6 v 4.
    raw["info"]["participants"][5]["teamId"] = 100
    assert "does not have each role exactly once" in skip_reason(raw)


def test_no_single_winner_is_skipped(raw):
    raw["info"]["teams"][1]["win"] = True
    assert skip_reason(raw) == "no single winning team"


def test_unreadable_game_version_is_skipped(raw):
    raw["info"]["gameVersion"] = "weird"
    assert skip_reason(raw) in {"missing or malformed data", "unreadable game version"}


@pytest.mark.parametrize(
    "path",
    [
        ("metadata",),
        ("info",),
        ("info", "queueId"),
        ("info", "gameDuration"),
        ("info", "participants"),
        ("info", "teams"),
        ("info", "gameCreation"),
        ("info", "gameVersion"),
    ],
)
def test_missing_data_is_skipped(raw, path):
    node = raw
    for key in path[:-1]:
        node = node[key]
    del node[path[-1]]
    assert skip_reason(raw) == "missing or malformed data"


def test_participant_missing_a_field_is_skipped(raw):
    del raw["info"]["participants"][0]["puuid"]
    assert skip_reason(raw) == "missing or malformed data"


def test_garbage_input_is_skipped():
    assert skip_reason({}) == "missing or malformed data"
    assert skip_reason({"metadata": None, "info": None}) == "missing or malformed data"


def test_parse_does_not_mutate_the_input(raw):
    before = copy.deepcopy(raw)
    parse_match(raw)
    assert raw == before


def test_skip_match_str_is_the_reason():
    assert str(SkipMatch("because")) == "because"


def test_a_match_from_another_region_is_skipped(raw):
    # Riot's Americas lookup also returns BR/LAN/LAS games; only NA1 ids are kept.
    raw["metadata"]["matchId"] = "BR1_5000000001"
    assert skip_reason(raw) == "not a North America match"
