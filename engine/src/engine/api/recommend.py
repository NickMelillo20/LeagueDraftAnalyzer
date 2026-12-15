"""POST /recommend: ranked champion suggestions for one open role.

Read-only: it reads the stats tables and never calls Riot. All scoring lives in
engine.recommend.score; this file only validates the request and wires things together.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from engine.db.session import get_session
from engine.recommend.score import Candidate, Factor, recommend
from engine.recommend.stats_loader import champion_names, load_stats, patches_with_stats

router = APIRouter()

Side = Literal["blue", "red"]
Role = Literal["top", "jungle", "middle", "bottom", "support"]

NO_STATS_WARNING = "No stats yet: run the crawl and `python -m engine.stats rebuild`."

__all__ = ["Candidate", "Factor"]  # re-exported so the OpenAPI schema names live here


class PickIn(BaseModel):
    champion_id: int
    role: Role | None = None


class TeamDraft(BaseModel):
    picks: list[PickIn] = []
    bans: list[int] = []


class RecommendRequest(BaseModel):
    patch: str | None = None
    side: Side
    role: Role
    blue: TeamDraft
    red: TeamDraft
    limit: int = Field(default=5, ge=1, le=10)

    @model_validator(mode="after")
    def no_champion_twice(self) -> "RecommendRequest":
        seen: set[int] = set()
        for team in (self.blue, self.red):
            for champion_id in [pick.champion_id for pick in team.picks] + team.bans:
                if champion_id in seen:
                    raise ValueError(f"champion {champion_id} appears more than once in the draft")
                seen.add(champion_id)
        return self


class RecommendResponse(BaseModel):
    patch: str | None
    side: Side
    role: Role
    candidates: list[Candidate]
    avoid: list[Candidate]
    warnings: list[str]


@router.post("/recommend", response_model=RecommendResponse)
def post_recommend(
    request: RecommendRequest, session: Annotated[Session, Depends(get_session)]
) -> RecommendResponse:
    available = patches_with_stats(session)
    if request.patch is None:
        patch = available[-1] if available else None
    elif request.patch in available:
        patch = request.patch
    else:
        raise HTTPException(status_code=404, detail=f"No stats for patch {request.patch}")

    if patch is None:
        return RecommendResponse(
            patch=None,
            side=request.side,
            role=request.role,
            candidates=[],
            avoid=[],
            warnings=[NO_STATS_WARNING],
        )

    ally_team = request.blue if request.side == "blue" else request.red
    enemy_team = request.red if request.side == "blue" else request.blue
    ally_picks = [(pick.champion_id, pick.role) for pick in ally_team.picks]
    enemy_picks = [(pick.champion_id, pick.role) for pick in enemy_team.picks]
    unavailable = {
        champion_id
        for team in (request.blue, request.red)
        for champion_id in [pick.champion_id for pick in team.picks] + team.bans
    }

    stats = load_stats(
        session,
        patch,
        role=request.role,
        enemy_laner=next((cid for cid, role in enemy_picks if role == request.role), None),
        allies=[(cid, role) for cid, role in ally_picks if role and role != request.role],
    )
    result = recommend(
        stats,
        role=request.role,
        ally_picks=ally_picks,
        enemy_picks=enemy_picks,
        unavailable=unavailable,
        names=champion_names(session),
        limit=request.limit,
    )
    return RecommendResponse(
        patch=patch,
        side=request.side,
        role=request.role,
        candidates=result.candidates,
        avoid=result.avoid,
        warnings=result.warnings,
    )
