"""Small helpers shared by the stats tests: build matches straight in the database."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from engine.db.models import Match, MatchParticipant

NA_PREFIX = "NA1_"
ROLES = ("top", "jungle", "middle", "bottom", "support")
START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def add_match(
    session: Session,
    match_id: str,
    patch: str,
    blue: list[int],
    red: list[int],
    winner: str = "blue",
    *,
    minutes: int = 0,
    puuid_prefix: str = "p",
    region_prefix: str = NA_PREFIX,
) -> None:
    """Insert one match with 10 participants. `blue` and `red` list champion ids in ROLES order.

    The stored id is `NA1_` + match_id: only North America matches count in the statistics.
    """
    match_id = f"{region_prefix}{match_id}"
    session.add(
        Match(
            match_id=match_id,
            patch=patch,
            queue_id=420,
            game_creation=START + timedelta(minutes=minutes),
            duration_seconds=1800,
            winning_team=winner,
        )
    )
    session.flush()
    for team, champions in (("blue", blue), ("red", red)):
        for role, champion_id in zip(ROLES, champions, strict=True):
            session.add(
                MatchParticipant(
                    match_id=match_id,
                    team=team,
                    role=role,
                    puuid=f"{puuid_prefix}-{match_id}-{team}-{role}",
                    champion_id=champion_id,
                    win=(team == winner),
                )
            )
    session.flush()


BLUE = [1, 2, 3, 4, 5]
RED = [11, 12, 13, 14, 15]


def add_one_sided_patch(session: Session, patch: str, count: int = 40, prefix: str = "m") -> None:
    """`count` matches where the same blue team always beats the same red team."""
    for i in range(count):
        add_match(session, f"{prefix}{patch}-{i}", patch, BLUE, RED, "blue", minutes=i)
