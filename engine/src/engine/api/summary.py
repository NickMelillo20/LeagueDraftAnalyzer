"""GET /data-summary: how much real data every number in the app is built from."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.db.models import Match, Player
from engine.db.session import get_session
from engine.ingest.crawl import TIERS
from engine.riot.parse import NA_MATCH_PREFIX, RANKED_SOLO_QUEUE_ID

router = APIRouter()


class DataSummary(BaseModel):
    # Only games that count: ranked solo/duo on North America (see riot/parse.py).
    matches: int
    # Stored matches that do NOT meet those rules. Always 0 when the crawler did its job;
    # they are ignored by every statistic and by the model either way.
    ignored_matches: int
    players: int
    # The lowest ladder tier among the crawled players, e.g. "Emerald", or None if no players.
    lowest_tier: str | None
    patches: int
    newest_patch: str | None
    newest_patch_matches: int
    first_game: datetime | None
    last_game: datetime | None


def _patch_key(patch: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in patch.split("."))
    except ValueError:
        return (-1,)


@router.get("/data-summary", response_model=DataSummary)
def data_summary(session: Annotated[Session, Depends(get_session)]) -> DataSummary:
    counts = (
        Match.queue_id == RANKED_SOLO_QUEUE_ID,
        Match.match_id.startswith(NA_MATCH_PREFIX, autoescape=True),
    )
    total = session.scalar(select(func.count()).select_from(Match)) or 0
    by_patch = dict(
        session.execute(
            select(Match.patch, func.count()).where(*counts).group_by(Match.patch)
        ).all()
    )
    matches = sum(by_patch.values())
    newest = max(by_patch, key=_patch_key) if by_patch else None
    first, last = session.execute(
        select(func.min(Match.game_creation), func.max(Match.game_creation)).where(*counts)
    ).one()

    tiers = set(session.scalars(select(Player.tier).distinct()))
    # TIERS is ordered best to worst, so the worst tier present is the last one in it.
    present = [tier for tier in TIERS if tier in tiers]
    lowest = present[-1].capitalize() if present else None

    return DataSummary(
        matches=matches,
        ignored_matches=total - matches,
        players=session.scalar(select(func.count()).select_from(Player)) or 0,
        lowest_tier=lowest,
        patches=len(by_patch),
        newest_patch=newest,
        newest_patch_matches=by_patch.get(newest, 0) if newest else 0,
        first_game=first,
        last_game=last,
    )
