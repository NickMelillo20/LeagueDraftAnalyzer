"""GET /champions: the champion list the draft board shows."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.db.models import Champion, ChampionRoleStat
from engine.db.session import get_session
from engine.ingest.ddragon import champion_image_url, latest_synced_patch
from engine.recommend.stats_loader import patches_with_stats

router = APIRouter()


class ChampionOut(BaseModel):
    id: int
    slug: str
    name: str
    title: str
    tags: list[str]
    image_url: str
    # Games played per lane (top/jungle/middle/bottom/support) on `role_games_patch`.
    # Empty when we have no match stats for this champion. The draft board uses it to
    # suggest a lane when a champion is picked; nothing about lanes is hardcoded.
    role_games: dict[str, int]


class ChampionListOut(BaseModel):
    # None until the first Data Dragon sync has run.
    patch: str | None
    champions: list[ChampionOut]
    # The match-stats patch `role_games` was counted on (newest with stats), or None.
    role_games_patch: str | None


def _role_games(session: Session) -> tuple[str | None, dict[int, dict[str, int]]]:
    """Games per champion and lane on the newest patch that has stats: one grouped query."""
    patches = patches_with_stats(session)
    if not patches:
        return None, {}
    patch = patches[-1]
    rows = session.execute(
        select(
            ChampionRoleStat.champion_id,
            ChampionRoleStat.role,
            func.sum(ChampionRoleStat.games),
        )
        .where(ChampionRoleStat.patch == patch)
        .group_by(ChampionRoleStat.champion_id, ChampionRoleStat.role)
    ).all()
    result: dict[int, dict[str, int]] = {}
    for champion_id, role, games in rows:
        result.setdefault(champion_id, {})[role] = int(games)
    return patch, result


@router.get("/champions", response_model=ChampionListOut)
def list_champions(session: Annotated[Session, Depends(get_session)]) -> ChampionListOut:
    patch = latest_synced_patch(session)
    rows = session.scalars(select(Champion).order_by(Champion.name)).all()
    role_patch, role_games = _role_games(session)
    return ChampionListOut(
        patch=patch,
        role_games_patch=role_patch,
        champions=[
            ChampionOut(
                id=row.id,
                slug=row.slug,
                name=row.name,
                title=row.title,
                tags=row.tags,
                # Built from the row's own patch so the image always exists on the CDN.
                image_url=champion_image_url(row.patch, row.image_file),
                role_games=role_games.get(row.id, {}),
            )
            for row in rows
        ],
    )
