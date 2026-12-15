"""POST /lane-matchups: how each lane of a draft in progress is going, from real match data.

For every lane where both teams already have a champion, this looks up how often the blue
champion beat the red one when they met in that lane, across every patch we have stored
(matchups are rare, so pooling patches gives much more data than one patch would). The
win rate is smoothed the same way the recommender smooths it, so a 3-0 record never
shouts "major advantage".

Read-only. All numbers come from the stats tables; only the thresholds below are choices.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.db.models import MatchupStat
from engine.db.session import get_session
from engine.predict.features import ROLES
from engine.stats.smoothing import LOW_DATA_GAMES_MATCHUP, PRIOR_GAMES_MATCHUP, smoothed_win_rate

router = APIRouter()

# Edge = smoothed blue win rate minus 50%, in percentage points.
MAJOR_EDGE = 4.0  # a lane this lopsided decides games often enough to call out loudly
CLEAR_EDGE = 1.5  # a visible but modest advantage

Role = Literal["top", "jungle", "middle", "bottom", "support"]
Level = Literal["major", "clear", "even", "no_data"]


class LanePair(BaseModel):
    role: Role
    blue_id: int
    red_id: int


class LaneMatchupRequest(BaseModel):
    lanes: list[LanePair] = Field(max_length=len(ROLES))


class LaneMatchup(BaseModel):
    role: Role
    blue_id: int
    red_id: int
    # Games in which these two champions met in this lane (all stored patches).
    games: int
    # Smoothed share of those games blue's champion won, 0-1. 0.5 when there is no data.
    blue_win_rate: float
    # blue_win_rate minus 50%, in percentage points. Positive means blue is ahead.
    edge: float
    level: Level
    # Which side is ahead; None when the lane is even or there is no data.
    favors: Literal["blue", "red"] | None
    # True when there are too few games to lean on this number.
    low_data: bool


class LaneMatchupResponse(BaseModel):
    lanes: list[LaneMatchup]


def classify(games: int, edge: float) -> tuple[Level, Literal["blue", "red"] | None]:
    """Turn an edge into a callout level. Pure, so the thresholds are easy to test."""
    if games == 0:
        return "no_data", None
    size = abs(edge)
    side: Literal["blue", "red"] = "blue" if edge > 0 else "red"
    if size >= MAJOR_EDGE:
        return "major", side
    if size >= CLEAR_EDGE:
        return "clear", side
    return "even", None


@router.post("/lane-matchups", response_model=LaneMatchupResponse)
def lane_matchups(
    request: LaneMatchupRequest, session: Annotated[Session, Depends(get_session)]
) -> LaneMatchupResponse:
    results: list[LaneMatchup] = []
    for lane in request.lanes:
        games, wins = session.execute(
            select(
                func.coalesce(func.sum(MatchupStat.games), 0),
                func.coalesce(func.sum(MatchupStat.wins), 0),
            ).where(
                MatchupStat.role == lane.role,
                MatchupStat.champion_id == lane.blue_id,
                MatchupStat.opponent_id == lane.red_id,
            )
        ).one()
        games, wins = int(games), int(wins)
        rate = smoothed_win_rate(wins, games, PRIOR_GAMES_MATCHUP)
        edge = (rate - 0.5) * 100
        level, favors = classify(games, edge)
        results.append(
            LaneMatchup(
                role=lane.role,
                blue_id=lane.blue_id,
                red_id=lane.red_id,
                games=games,
                blue_win_rate=rate,
                edge=round(edge, 2),
                level=level,
                favors=favors,
                low_data=games < LOW_DATA_GAMES_MATCHUP,
            )
        )
    return LaneMatchupResponse(lanes=results)
