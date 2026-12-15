"""Load stored matches as drafts with their outcome, oldest first.

Two set-based queries (all matches, then all their participants) and grouping in Python,
instead of one query per match. Matches whose participants do not cover all five lanes on
both teams are skipped: the model needs complete drafts.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.db.models import Match, MatchParticipant
from engine.predict.features import ROLES, Draft
from engine.riot.parse import NA_MATCH_PREFIX, RANKED_SOLO_QUEUE_ID


@dataclass(frozen=True)
class MatchRow:
    match_id: str
    game_creation: datetime
    patch: str
    draft: Draft
    blue_won: bool


def load_matches(session: Session, *, since: datetime | None = None) -> list[MatchRow]:
    """Complete matches ordered by (game_creation, match_id), optionally from `since` on."""
    match_query = select(
        Match.match_id, Match.game_creation, Match.patch, Match.winning_team
    ).order_by(Match.game_creation, Match.match_id)
    participant_query = select(
        MatchParticipant.match_id,
        MatchParticipant.team,
        MatchParticipant.role,
        MatchParticipant.champion_id,
    ).join(Match, Match.match_id == MatchParticipant.match_id)
    # Ranked solo/duo on North America only, even if something else ever got stored.
    only_ranked_na = (
        Match.queue_id == RANKED_SOLO_QUEUE_ID,
        Match.match_id.startswith(NA_MATCH_PREFIX, autoescape=True),
    )
    match_query = match_query.where(*only_ranked_na)
    participant_query = participant_query.where(*only_ranked_na)
    if since is not None:
        match_query = match_query.where(Match.game_creation >= since)
        participant_query = participant_query.where(Match.game_creation >= since)

    teams_by_match: dict[str, dict[str, dict[str, int]]] = {}
    for match_id, team, role, champion_id in session.execute(participant_query):
        teams_by_match.setdefault(match_id, {"blue": {}, "red": {}})[team][role] = champion_id

    rows: list[MatchRow] = []
    for match_id, game_creation, patch, winning_team in session.execute(match_query):
        teams = teams_by_match.get(match_id)
        if teams is None or any(set(teams[side]) != set(ROLES) for side in ("blue", "red")):
            continue
        rows.append(
            MatchRow(
                match_id=match_id,
                game_creation=game_creation,
                patch=patch,
                draft=Draft(blue=teams["blue"], red=teams["red"]),
                blue_won=winning_team == "blue",
            )
        )
    return rows
