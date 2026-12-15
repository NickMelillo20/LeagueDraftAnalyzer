"""Turn a raw match-v5 payload into the few fields the draft model needs.

Matches we cannot use for draft statistics raise SkipMatch with a reason, so the
ingestion job can count why matches were dropped instead of failing.
"""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

Team = Literal["blue", "red"]
Role = Literal["top", "jungle", "middle", "bottom", "support"]

RANKED_SOLO_QUEUE_ID = 420
# Riot's "Americas" match lookup also returns games played on BR, LAN and LAS. North America
# matches have ids that start with the platform name, so we keep only those.
NA_MATCH_PREFIX = "NA1_"
MIN_DURATION_SECONDS = 300  # shorter games are remakes

_TEAMS: dict[int, Team] = {100: "blue", 200: "red"}
_ROLES: dict[str, Role] = {
    "TOP": "top",
    "JUNGLE": "jungle",
    "MIDDLE": "middle",
    "BOTTOM": "bottom",
    "UTILITY": "support",
}


class ParsedParticipant(BaseModel):
    puuid: str
    team: Team
    champion_id: int
    role: Role
    win: bool


class ParsedBan(BaseModel):
    team: Team
    pick_turn: int
    champion_id: int


class ParsedMatch(BaseModel):
    match_id: str
    patch: str  # "MAJOR.MINOR", e.g. "15.24"
    queue_id: int
    game_creation: datetime  # timezone-aware, UTC
    duration_seconds: int
    winning_team: Team
    participants: list[ParsedParticipant]
    bans: list[ParsedBan]


class SkipMatch(Exception):
    """The match is valid but unusable for draft statistics."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def parse_match(raw: dict[str, Any]) -> ParsedMatch:
    try:
        return _parse(raw)
    except SkipMatch:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, ValidationError):
        raise SkipMatch("missing or malformed data") from None


def _parse(raw: dict[str, Any]) -> ParsedMatch:
    match_id = raw["metadata"]["matchId"]
    info = raw["info"]

    if not str(match_id).startswith(NA_MATCH_PREFIX):
        raise SkipMatch("not a North America match")

    queue_id = info["queueId"]
    if queue_id != RANKED_SOLO_QUEUE_ID:
        raise SkipMatch(f"queue {queue_id} is not ranked solo")

    duration = int(info["gameDuration"])
    participants_raw = info["participants"]
    if (
        info.get("gameEndedInEarlySurrender")
        or any(p.get("gameEndedInEarlySurrender") for p in participants_raw)
        or duration < MIN_DURATION_SECONDS
    ):
        raise SkipMatch("remake or early surrender")

    if len(participants_raw) != 10:
        raise SkipMatch(f"expected 10 participants, got {len(participants_raw)}")

    participants: list[ParsedParticipant] = []
    for p in participants_raw:
        role = _ROLES.get(p.get("teamPosition", ""))
        team = _TEAMS.get(p["teamId"])
        if role is None or team is None:
            raise SkipMatch("participant without a valid team or role")
        participants.append(
            ParsedParticipant(
                puuid=p["puuid"],
                team=team,
                champion_id=p["championId"],
                role=role,
                win=bool(p["win"]),
            )
        )

    for team in ("blue", "red"):
        roles = sorted(p.role for p in participants if p.team == team)
        if roles != sorted(_ROLES.values()):
            raise SkipMatch(f"{team} team does not have each role exactly once")

    winners = [_TEAMS[t["teamId"]] for t in info["teams"] if t["win"]]
    if len(winners) != 1:
        raise SkipMatch("no single winning team")

    bans = [
        ParsedBan(team=_TEAMS[t["teamId"]], pick_turn=b["pickTurn"], champion_id=b["championId"])
        for t in info["teams"]
        for b in t.get("bans", [])
        if b["championId"] >= 0  # -1 means the ban was skipped
    ]

    major, minor, *_ = str(info["gameVersion"]).split(".")
    if not (major.isdigit() and minor.isdigit()):
        raise SkipMatch("unreadable game version")

    return ParsedMatch(
        match_id=match_id,
        patch=f"{major}.{minor}",
        queue_id=queue_id,
        game_creation=datetime.fromtimestamp(info["gameCreation"] / 1000, tz=UTC),
        duration_seconds=duration,
        winning_team=winners[0],
        participants=participants,
        bans=bans,
    )
