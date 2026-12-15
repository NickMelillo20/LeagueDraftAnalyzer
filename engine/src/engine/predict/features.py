"""Turn a finished draft into numbers a model can use. Pure functions: no database, no HTTP.

A draft is ten champions, one per lane per team. The features compare the two teams, so
every value is "how much does this favor BLUE": positive helps blue, negative helps red,
and swapping the teams flips the sign of every feature.

  role_edge_<lane>    blue champion's smoothed win rate in that lane minus red's
  matchup_edge_<lane> blue champion's smoothed win rate against the red laner, minus 50%
  synergy_edge        average teammate-pair strength of blue minus the same for red

All inputs are raw win/game counts (StatsCounts) that are smoothed here, with the same
smoothing constants the recommender uses (engine.stats.smoothing).

Leakage warning (why StatsCounts can remove a match): if a training match's own result is
inside the counts used to build its features, the model sees the answer. Training therefore
removes each match from the counts before building its features (leave-one-out) and adds it
back afterwards.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import combinations

from engine.stats.smoothing import (
    PRIOR_GAMES_MATCHUP,
    PRIOR_GAMES_ROLE,
    PRIOR_GAMES_SYNERGY,
    smoothed_win_rate,
)

ROLES = ("top", "jungle", "middle", "bottom", "support")

FEATURE_NAMES: tuple[str, ...] = (
    *(f"role_edge_{role}" for role in ROLES),
    *(f"matchup_edge_{role}" for role in ROLES),
    "synergy_edge",
)

_ROLE_WORDS = {
    "top": "Top lane",
    "jungle": "Jungle",
    "middle": "Mid lane",
    "bottom": "Bot lane",
    "support": "Support",
}

FEATURE_LABELS: dict[str, str] = {
    **{f"role_edge_{role}": f"{_ROLE_WORDS[role]} champion strength" for role in ROLES},
    **{f"matchup_edge_{role}": f"{_ROLE_WORDS[role]} matchup" for role in ROLES},
    "synergy_edge": "Team synergy",
}

# The ten unordered lane pairs on one team.
_ROLE_PAIRS = tuple(combinations(ROLES, 2))


@dataclass(frozen=True)
class Draft:
    """A finished draft: lane -> champion id for each team."""

    blue: Mapping[str, int]
    red: Mapping[str, int]

    def __post_init__(self) -> None:
        for name, team in (("blue", self.blue), ("red", self.red)):
            if set(team) != set(ROLES):
                raise ValueError(
                    f"{name} team must have exactly the lanes {ROLES}, got {sorted(team)}"
                )


@dataclass
class StatsCounts:
    """Raw win/game counts for lane champions, lane matchups and teammate pairs.

    Every value is a [games, wins] pair, keyed like the stats tables.
    """

    champion_role: dict[tuple[int, str], list[int]] = field(default_factory=dict)
    matchup: dict[tuple[str, int, int], list[int]] = field(default_factory=dict)
    synergy: dict[tuple[int, str, int, str], list[int]] = field(default_factory=dict)

    def add_match(self, draft: Draft, blue_won: bool, sign: int = 1) -> None:
        """Count one match (sign=1) or take it back out (sign=-1, for leave-one-out).

        Mirrors engine.stats.aggregate: matchups and synergies are stored as ordered rows (both
        directions) and a mirror matchup (same champion on both sides of a lane) is skipped.
        Removing a match that was never added raises ValueError and changes nothing.
        """
        if sign not in (1, -1):
            raise ValueError(f"sign must be 1 or -1, got {sign}")

        updates: list[tuple[dict, tuple, int]] = []  # (table, key, won) with won in {0, 1}
        for team, won in ((draft.blue, blue_won), (draft.red, not blue_won)):
            for role in ROLES:
                updates.append((self.champion_role, (team[role], role), int(won)))
            for role_a, role_b in _ROLE_PAIRS:
                a, b = team[role_a], team[role_b]
                updates.append((self.synergy, (a, role_a, b, role_b), int(won)))
                updates.append((self.synergy, (b, role_b, a, role_a), int(won)))
        for role in ROLES:
            blue_champ, red_champ = draft.blue[role], draft.red[role]
            if blue_champ == red_champ:
                continue
            updates.append((self.matchup, (role, blue_champ, red_champ), int(blue_won)))
            updates.append((self.matchup, (role, red_champ, blue_champ), int(not blue_won)))

        if sign == -1:
            # Validate first so a failed removal leaves the counts untouched.
            needed: dict[tuple[int, tuple], list[int]] = {}
            for table, key, won in updates:
                entry = needed.setdefault((id(table), key), [0, 0])
                entry[0] += 1
                entry[1] += won
            tables = {id(t): t for t, _, _ in updates}
            for (table_id, key), (games, wins) in needed.items():
                have = tables[table_id].get(key)
                if have is None or have[0] < games or have[1] < wins:
                    raise ValueError("cannot remove a match that was not counted")

        for table, key, won in updates:
            entry = table.setdefault(key, [0, 0])
            entry[0] += sign
            entry[1] += sign * won
            if entry[0] == 0:
                # Keep the dicts free of empty rows so add-then-remove returns to empty.
                del table[key]

    # ---- JSON (the saved model carries the counts it was trained with) -----------------

    def to_json(self) -> dict:
        return {
            "champion_role": {f"{c}:{r}": list(v) for (c, r), v in self.champion_role.items()},
            "matchup": {f"{r}:{a}:{b}": list(v) for (r, a, b), v in self.matchup.items()},
            "synergy": {
                f"{a}:{ra}:{b}:{rb}": list(v) for (a, ra, b, rb), v in self.synergy.items()
            },
        }

    @classmethod
    def from_json(cls, data: Mapping) -> "StatsCounts":
        champion_role: dict[tuple[int, str], list[int]] = {}
        for key, value in data.get("champion_role", {}).items():
            champ, role = key.split(":")
            champion_role[(int(champ), role)] = [int(value[0]), int(value[1])]
        matchup: dict[tuple[str, int, int], list[int]] = {}
        for key, value in data.get("matchup", {}).items():
            role, a, b = key.split(":")
            matchup[(role, int(a), int(b))] = [int(value[0]), int(value[1])]
        synergy: dict[tuple[int, str, int, str], list[int]] = {}
        for key, value in data.get("synergy", {}).items():
            a, ra, b, rb = key.split(":")
            synergy[(int(a), ra, int(b), rb)] = [int(value[0]), int(value[1])]
        return cls(champion_role=champion_role, matchup=matchup, synergy=synergy)


def _rate(counts: list[int] | None, prior_games: float) -> float:
    games, wins = counts if counts is not None else (0, 0)
    return smoothed_win_rate(wins, games, prior_games)


def _role_rate(stats: StatsCounts, champion_id: int, role: str) -> float:
    return _rate(stats.champion_role.get((champion_id, role)), PRIOR_GAMES_ROLE)


def _team_synergy(stats: StatsCounts, team: Mapping[str, int]) -> float:
    """Average (smoothed pair win rate - 50%) over the ten teammate pairs of one team."""
    total = 0.0
    for role_a, role_b in _ROLE_PAIRS:
        counts = stats.synergy.get((team[role_a], role_a, team[role_b], role_b))
        total += _rate(counts, PRIOR_GAMES_SYNERGY) - 0.5
    return total / len(_ROLE_PAIRS)


def build_features(draft: Draft, stats: StatsCounts) -> list[float]:
    """The 11 features of FEATURE_NAMES, in order. Positive favors blue."""
    role_edges = [
        _role_rate(stats, draft.blue[role], role) - _role_rate(stats, draft.red[role], role)
        for role in ROLES
    ]
    matchup_edges = []
    for role in ROLES:
        counts = stats.matchup.get((role, draft.blue[role], draft.red[role]))
        matchup_edges.append(0.0 if counts is None else _rate(counts, PRIOR_GAMES_MATCHUP) - 0.5)
    synergy_edge = _team_synergy(stats, draft.blue) - _team_synergy(stats, draft.red)
    return [*role_edges, *matchup_edges, synergy_edge]


def blue_win_rate_baseline(draft: Draft, stats: StatsCounts) -> float:
    """Baseline "higher average champion win rate wins": positive favors blue."""
    blue = sum(_role_rate(stats, draft.blue[role], role) for role in ROLES) / len(ROLES)
    red = sum(_role_rate(stats, draft.red[role], role) for role in ROLES) / len(ROLES)
    return blue - red
