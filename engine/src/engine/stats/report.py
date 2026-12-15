"""Data-quality report: is there enough data for the statistics to be trusted?

Reads the stored matches and the aggregated stats tables and answers questions like
"how many games per patch?", "how many champions have enough games in each role?" and
"do the best and worst champions look sensible?". It never writes to the database.
"""

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from engine.db.models import (
    Champion,
    ChampionRoleStat,
    Match,
    MatchParticipant,
    MatchupStat,
    SynergyStat,
)
from engine.stats.smoothing import (
    LOW_DATA_GAMES,
    LOW_DATA_GAMES_MATCHUP,
    LOW_DATA_GAMES_SYNERGY,
    PRIOR_GAMES_ROLE,
    smoothed_win_rate,
)

ROLE_ORDER = ("top", "jungle", "middle", "bottom", "support")
# Fewer matches than this on one patch and the statistics will be noisy.
MIN_MATCHES_PER_PATCH = 1000
TOP_N = 5


@dataclass
class RoleCoverage:
    role: str
    champions_seen: int
    champions_with_enough_games: int


@dataclass
class RankedRow:
    champion_id: int
    name: str
    role: str
    games: int
    wins: int
    raw_rate: float
    smoothed_rate: float


@dataclass
class PatchReport:
    patch: str
    matches: int
    first_game: datetime | None
    last_game: datetime | None
    players: int
    roles: list[RoleCoverage] = field(default_factory=list)
    champion_role_rows: int = 0
    low_data_share: float | None = None
    matchup_rows: int = 0
    matchup_covered_share: float | None = None
    synergy_rows: int = 0
    synergy_covered_share: float | None = None
    top: list[RankedRow] = field(default_factory=list)
    bottom: list[RankedRow] = field(default_factory=list)


@dataclass
class QualityReport:
    patches: list[PatchReport] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _patch_key(patch: str) -> tuple[int, ...]:
    """Sort "15.9" before "15.10": compare the numbers, not the text."""
    try:
        return tuple(int(part) for part in patch.split("."))
    except ValueError:
        return (-1,)


def _share(part: int, total: int) -> float | None:
    return None if total == 0 else part / total


def _covered_share(session: Session, model, patch: str, threshold: int) -> tuple[int, float | None]:
    total = session.scalar(select(func.count()).where(model.patch == patch)) or 0
    enough = (
        session.scalar(select(func.count()).where(model.patch == patch, model.games >= threshold))
        or 0
    )
    return total, _share(enough, total)


def _patch_report(session: Session, patch: str, names: dict[int, str]) -> PatchReport:
    matches, first_game, last_game = session.execute(
        select(func.count(), func.min(Match.game_creation), func.max(Match.game_creation)).where(
            Match.patch == patch
        )
    ).one()
    players = (
        session.scalar(
            select(func.count(func.distinct(MatchParticipant.puuid)))
            .join(Match, Match.match_id == MatchParticipant.match_id)
            .where(Match.patch == patch)
        )
        or 0
    )
    report = PatchReport(
        patch=patch, matches=matches, first_game=first_game, last_game=last_game, players=players
    )

    # Champion-by-role rows: coverage per role, the low-data share, and the ranking.
    rows = session.execute(
        select(
            ChampionRoleStat.champion_id,
            ChampionRoleStat.role,
            ChampionRoleStat.games,
            ChampionRoleStat.wins,
        ).where(ChampionRoleStat.patch == patch)
    ).all()
    report.champion_role_rows = len(rows)
    low = sum(1 for row in rows if row.games < LOW_DATA_GAMES)
    report.low_data_share = _share(low, len(rows))

    by_role: dict[str, list] = {}
    for row in rows:
        by_role.setdefault(row.role, []).append(row)
    for role in ROLE_ORDER:
        role_rows = by_role.get(role, [])
        report.roles.append(
            RoleCoverage(
                role=role,
                champions_seen=len(role_rows),
                champions_with_enough_games=sum(1 for r in role_rows if r.games >= LOW_DATA_GAMES),
            )
        )

    ranked = [
        RankedRow(
            champion_id=row.champion_id,
            name=names.get(row.champion_id, str(row.champion_id)),
            role=row.role,
            games=row.games,
            wins=row.wins,
            raw_rate=row.wins / row.games,
            smoothed_rate=smoothed_win_rate(row.wins, row.games, PRIOR_GAMES_ROLE),
        )
        for row in rows
        if row.games >= LOW_DATA_GAMES
    ]
    # Ties are broken by champion id and role so the output is always the same.
    ranked.sort(key=lambda r: (-r.smoothed_rate, r.champion_id, r.role))
    report.top = ranked[:TOP_N]
    report.bottom = list(reversed(ranked[TOP_N:][-TOP_N:]))

    report.matchup_rows, report.matchup_covered_share = _covered_share(
        session, MatchupStat, patch, LOW_DATA_GAMES_MATCHUP
    )
    report.synergy_rows, report.synergy_covered_share = _covered_share(
        session, SynergyStat, patch, LOW_DATA_GAMES_SYNERGY
    )
    return report


def build_report(session: Session, patch: str | None = None) -> QualityReport:
    """Summarise data quality for one patch, or for every patch that has matches."""
    names = dict(session.execute(select(Champion.id, Champion.name)).all())
    if patch is not None:
        patches = [patch]
    else:
        stored = set(session.scalars(select(Match.patch).distinct()))
        stored |= set(session.scalars(select(ChampionRoleStat.patch).distinct()))
        patches = sorted(stored, key=_patch_key, reverse=True)

    report = QualityReport()
    if not patches:
        report.warnings.append("No matches stored yet: run the crawl first.")
        return report

    for name in patches:
        patch_report = _patch_report(session, name, names)
        report.patches.append(patch_report)
        if patch_report.matches == 0:
            report.warnings.append(f"Patch {name}: no matches stored.")
        elif patch_report.matches < MIN_MATCHES_PER_PATCH:
            report.warnings.append(
                f"Patch {name}: only {patch_report.matches} matches, so the stats will be noisy "
                f"(aim for at least {MIN_MATCHES_PER_PATCH})."
            )
        if patch_report.matches > 0 and patch_report.champion_role_rows == 0:
            report.warnings.append(
                f"Patch {name}: has matches but no stats rows. "
                "Run: uv run python -m engine.stats rebuild"
            )
    return report


# ---- Plain-text output --------------------------------------------------------


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _day(value: datetime | None) -> str:
    return "n/a" if value is None else value.strftime("%Y-%m-%d")


def _format_rows(title: str, rows: list[RankedRow]) -> list[str]:
    if not rows:
        return [f"  {title}: not enough champion-role pairs with {LOW_DATA_GAMES}+ games"]
    lines = [f"  {title} (smoothed win rate, games in brackets):"]
    for row in rows:
        lines.append(
            f"    {row.name:<16} {row.role:<8} {row.smoothed_rate * 100:5.1f}%  "
            f"(raw {row.raw_rate * 100:5.1f}%, {row.games} games)"
        )
    return lines


def format_report(report: QualityReport) -> str:
    lines = ["=== Data quality report ==="]
    if not report.patches:
        lines.append("No data.")
    for p in report.patches:
        lines += [
            "",
            f"Patch {p.patch}",
            f"  Matches: {p.matches}   Players: {p.players}   "
            f"Dates: {_day(p.first_game)} to {_day(p.last_game)}",
            f"  Champion-role pairs: {p.champion_role_rows}   "
            f"with under {LOW_DATA_GAMES} games: {_pct(p.low_data_share)}",
        ]
        for coverage in p.roles:
            lines.append(
                f"    {coverage.role:<8} {coverage.champions_seen:>3} champions seen, "
                f"{coverage.champions_with_enough_games:>3} with {LOW_DATA_GAMES}+ games"
            )
        lines += [
            f"  Matchups: {p.matchup_rows} rows, {_pct(p.matchup_covered_share)} "
            f"have {LOW_DATA_GAMES_MATCHUP}+ games",
            f"  Synergies: {p.synergy_rows} rows, {_pct(p.synergy_covered_share)} "
            f"have {LOW_DATA_GAMES_SYNERGY}+ games",
        ]
        lines += _format_rows("Highest", p.top)
        lines += _format_rows("Lowest", p.bottom)
    if report.warnings:
        lines += ["", "Warnings:"]
        lines += [f"  - {warning}" for warning in report.warnings]
    return "\n".join(lines)
