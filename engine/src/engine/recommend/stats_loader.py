"""Load the stats rows one recommendation needs. Read-only; this is the only place that
touches the database for /recommend, so the scoring stays pure."""

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from engine.db.models import Champion, ChampionRoleStat, MatchupStat, SynergyStat
from engine.recommend.score import StatsTable


def _patch_key(patch: str) -> tuple[int, ...]:
    # "15.10" must sort after "15.9", which plain text sorting gets wrong.
    return tuple(int(part) for part in patch.split(".") if part.isdigit())


def patches_with_stats(session: Session) -> list[str]:
    rows = session.scalars(select(ChampionRoleStat.patch).distinct()).all()
    return sorted(rows, key=_patch_key)


def champion_names(session: Session) -> dict[int, str]:
    return dict(session.execute(select(Champion.id, Champion.name)).all())


def load_stats(
    session: Session,
    patch: str,
    *,
    role: str,
    enemy_laner: int | None,
    allies: list[tuple[int, str]],
) -> StatsTable:
    """Fetch only the rows this draft can use (about a few hundred), not whole tables."""
    champion_role = {
        (row.champion_id, row.role): (row.games, row.wins)
        for row in session.scalars(
            select(ChampionRoleStat).where(
                ChampionRoleStat.patch == patch, ChampionRoleStat.role == role
            )
        )
    }

    matchup: dict[tuple[str, int, int], tuple[int, int]] = {}
    if enemy_laner is not None:
        for row in session.scalars(
            select(MatchupStat).where(
                MatchupStat.patch == patch,
                MatchupStat.role == role,
                MatchupStat.opponent_id == enemy_laner,
            )
        ):
            matchup[(row.role, row.champion_id, row.opponent_id)] = (row.games, row.wins)

    synergy: dict[tuple[int, str, int, str], tuple[int, int]] = {}
    if allies:
        pairs = or_(
            *(
                and_(SynergyStat.ally_id == ally_id, SynergyStat.ally_role == ally_role)
                for ally_id, ally_role in allies
            )
        )
        for row in session.scalars(
            select(SynergyStat).where(SynergyStat.patch == patch, SynergyStat.role == role, pairs)
        ):
            synergy[(row.champion_id, row.role, row.ally_id, row.ally_role)] = (
                row.games,
                row.wins,
            )

    return StatsTable(champion_role=champion_role, matchup=matchup, synergy=synergy)
