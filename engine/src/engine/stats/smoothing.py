"""Win-rate smoothing. Pure functions: no database, no HTTP, easy to test.

Why smooth at all: a raw win rate from a small sample is misleading. A champion that
went 6-1 has a raw rate of 85.7%, but nobody believes it is that strong. Smoothing
pulls every rate toward a prior (50% by default) by pretending we also saw
`prior_games` extra games that went exactly at the prior rate:

    smoothed = (wins + prior_games * prior_rate) / (games + prior_games)

With few games the prior dominates; with thousands of games the real data dominates.
The raw game count is always kept next to the smoothed rate so explanations can say
"low data" instead of pretending to be sure.
"""

from typing import Literal

# How many "pseudo-games" of 50% each kind of statistic starts with. Larger numbers
# trust the prior longer. These are starting guesses, tuned in M6 by evaluating which
# values give the best out-of-sample predictions. They are not live champion statistics
# (those always come from the database), only a modelling choice.
PRIOR_GAMES_ROLE = 30  # a champion in a role: many games per pair, so a lighter prior
PRIOR_GAMES_MATCHUP = 40  # champion vs. lane opponent: far fewer games per pair
PRIOR_GAMES_SYNERGY = 40  # two allies together: also sparse

# Below these many games a number is flagged as "low data" in reports and explanations.
LOW_DATA_GAMES = 30
LOW_DATA_GAMES_MATCHUP = 20
LOW_DATA_GAMES_SYNERGY = 20

Confidence = Literal["low", "ok"]


def smoothed_win_rate(wins: int, games: int, prior_games: float, prior_rate: float = 0.5) -> float:
    """Win rate shrunk toward `prior_rate`, as a fraction between 0 and 1."""
    if games < 0:
        raise ValueError(f"games must be >= 0, got {games}")
    if not 0 <= wins <= games:
        raise ValueError(f"wins must be between 0 and games ({games}), got {wins}")
    if prior_games < 0:
        raise ValueError(f"prior_games must be >= 0, got {prior_games}")
    if not 0.0 <= prior_rate <= 1.0:
        raise ValueError(f"prior_rate must be between 0 and 1, got {prior_rate}")
    total = games + prior_games
    if total == 0:
        # No data and no prior: fall back to the prior rate instead of dividing by zero.
        return prior_rate
    return (wins + prior_games * prior_rate) / total


def confidence(games: int, threshold: int = LOW_DATA_GAMES) -> Confidence:
    """'low' when there are fewer than `threshold` games, otherwise 'ok'."""
    if games < 0:
        raise ValueError(f"games must be >= 0, got {games}")
    return "low" if games < threshold else "ok"
