"""Recommender v1: a transparent heuristic, as pure functions (no database, no HTTP).

For one open role it scores every available champion by adding up three kinds of evidence,
all taken from the stats tables (never hardcoded):

1. role     how well the champion does in this role overall
2. matchup  how it does against the enemy laner in the same role (if one is picked)
3. synergy  how it does alongside each ally already picked (averaged)

Every win rate is smoothed toward 50% first (engine.stats.smoothing), so a 6-1 record cannot
outrank a champion with a thousand games. The "explanation" is simply the list of factors
behind the score, which is why this version needs no model to be explainable.
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from engine.stats.smoothing import (
    LOW_DATA_GAMES,
    LOW_DATA_GAMES_MATCHUP,
    LOW_DATA_GAMES_SYNERGY,
    PRIOR_GAMES_MATCHUP,
    PRIOR_GAMES_ROLE,
    PRIOR_GAMES_SYNERGY,
    smoothed_win_rate,
)

# How much each factor counts, applied to its edge in percentage points over 50%.
# A lane matchup is the most direct evidence in a draft, so it counts double.
# These are starting guesses: M6/M8 will tune them by backtesting on held-out matches.
W_ROLE = 1.0
W_MATCHUP = 2.0
W_SYNERGY = 1.0

# Champions with fewer games than this in the role are too noisy to rank at all.
MIN_ROLE_GAMES = 20

AVOID_COUNT = 3

ROLE_NAMES = {
    "top": "Top",
    "jungle": "Jungle",
    "middle": "Mid",
    "bottom": "Bot",
    "support": "Support",
}

FactorKind = Literal["role", "matchup", "synergy"]


class Factor(BaseModel):
    kind: FactorKind
    label: str
    value: float  # smoothed win rate, 0-1
    games: int
    edge: float  # value - 0.5
    low_data: bool
    detail: str


class Candidate(BaseModel):
    champion_id: int
    score: float  # percentage points over 50%
    win_rate: float  # smoothed role win rate, 0-1
    games: int  # games in the role
    factors: list[Factor]
    summary: str


@dataclass(frozen=True)
class StatsTable:
    """(games, wins) lookups for one patch. Only the rows the request needs are loaded."""

    champion_role: dict[tuple[int, str], tuple[int, int]]  # (champion, role)
    matchup: dict[tuple[str, int, int], tuple[int, int]]  # (role, champion, opponent)
    synergy: dict[tuple[int, str, int, str], tuple[int, int]]  # (champion, role, ally, ally_role)


@dataclass(frozen=True)
class Recommendation:
    candidates: list[Candidate]
    avoid: list[Candidate]
    warnings: list[str]


def _percent(rate: float) -> str:
    return f"{rate * 100:.1f}%"


def _factor(
    kind: FactorKind,
    label: str,
    detail_template: str,
    wins: int,
    games: int,
    prior_games: float,
    low_threshold: int,
) -> Factor:
    value = smoothed_win_rate(wins, games, prior_games)
    return Factor(
        kind=kind,
        label=label,
        value=value,
        games=games,
        edge=value - 0.5,
        low_data=games < low_threshold,
        detail=detail_template.format(rate=_percent(value), games=games),
    )


def _name(names: dict[int, str], champion_id: int) -> str:
    return names.get(champion_id, f"champion {champion_id}")


def _summary(prefix: str, factors: list[Factor]) -> str:
    # Every number here is copied from a factor, nothing is computed or invented.
    clauses = [factor.detail for factor in factors]
    text = f"{prefix}: " + ", ".join(clauses) + "."
    low = [factor.label for factor in factors if factor.low_data]
    if low:
        text += " Low data: " + ", ".join(low) + "."
    return text


def _score(factors: list[Factor]) -> float:
    role = [f.edge for f in factors if f.kind == "role"]
    matchup = [f.edge for f in factors if f.kind == "matchup"]
    synergy = [f.edge for f in factors if f.kind == "synergy"]
    total = W_ROLE * sum(role) + W_MATCHUP * sum(matchup)
    if synergy:
        total += W_SYNERGY * (sum(synergy) / len(synergy))
    return total * 100.0  # fractions -> percentage points


def recommend(
    stats: StatsTable,
    *,
    role: str,
    ally_picks: list[tuple[int, str | None]],
    enemy_picks: list[tuple[int, str | None]],
    unavailable: set[int],
    names: dict[int, str],
    limit: int = 5,
) -> Recommendation:
    """Rank the champions that could still be picked for `role`."""
    role_name = ROLE_NAMES[role]
    warnings: list[str] = []

    taken = [cid for cid, r in ally_picks if r == role]
    if taken:
        warnings.append(f"{role_name} is already taken by {_name(names, taken[0])} on this team.")

    enemy_laner = next((cid for cid, r in enemy_picks if r == role), None)
    allies = [(cid, r) for cid, r in ally_picks if r is not None and r != role]

    scored: list[tuple[Candidate, bool]] = []
    too_noisy = 0
    for (champion_id, stat_role), (games, wins) in stats.champion_role.items():
        if stat_role != role or champion_id in unavailable:
            continue
        if games < MIN_ROLE_GAMES:
            too_noisy += 1
            continue

        factors = [
            _factor(
                "role",
                f"{role_name} win rate",
                "{rate} as " + role_name + " overall ({games} games)",
                wins,
                games,
                PRIOR_GAMES_ROLE,
                LOW_DATA_GAMES,
            )
        ]
        if enemy_laner is not None:
            row = stats.matchup.get((role, champion_id, enemy_laner))
            if row is not None:
                m_games, m_wins = row
                opponent = _name(names, enemy_laner)
                factors.append(
                    _factor(
                        "matchup",
                        f"vs {opponent}",
                        "{rate} vs " + opponent + " ({games} games)",
                        m_wins,
                        m_games,
                        PRIOR_GAMES_MATCHUP,
                        LOW_DATA_GAMES_MATCHUP,
                    )
                )
        for ally_id, ally_role in allies:
            row = stats.synergy.get((champion_id, role, ally_id, ally_role))
            if row is not None:
                s_games, s_wins = row
                ally = _name(names, ally_id)
                factors.append(
                    _factor(
                        "synergy",
                        f"with {ally}",
                        "{rate} with " + ally + " ({games} games)",
                        s_wins,
                        s_games,
                        PRIOR_GAMES_SYNERGY,
                        LOW_DATA_GAMES_SYNERGY,
                    )
                )

        score = _score(factors)
        scored.append(
            (
                Candidate(
                    champion_id=champion_id,
                    score=score,
                    win_rate=factors[0].value,
                    games=games,
                    factors=factors,
                    summary="",  # filled in once we know which list it lands in
                ),
                any(f.kind == "matchup" and f.edge > 0 for f in factors),
            )
        )

    if too_noisy:
        warnings.append(
            f"{too_noisy} champions left out: fewer than {MIN_ROLE_GAMES} games as {role_name} "
            "on this patch."
        )
    if not scored:
        warnings.append(f"No champion has enough games as {role_name} on this patch to rank.")

    # Best first; ties go to the bigger sample, then the lower id so results are stable.
    ranked = sorted(scored, key=lambda item: (-item[0].score, -item[0].games, item[0].champion_id))
    top = ranked[:limit]
    rest = ranked[limit:]
    worst = sorted(rest, key=lambda item: (item[0].score, -item[0].games, item[0].champion_id))[
        :AVOID_COUNT
    ]

    candidates = []
    for candidate, wins_lane in top:
        if wins_lane:
            prefix = "Strong in lane"
        elif candidate.score > 0:
            prefix = "Strong pick"
        else:
            prefix = "Best available"
        candidates.append(
            candidate.model_copy(update={"summary": _summary(prefix, candidate.factors)})
        )
    avoid = [
        candidate.model_copy(update={"summary": _summary("Weak pick here", candidate.factors)})
        for candidate, _ in worst
    ]
    return Recommendation(candidates=candidates, avoid=avoid, warnings=warnings)
