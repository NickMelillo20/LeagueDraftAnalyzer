"""Turn stored matches into per-patch win/loss counts.

Three tables are rebuilt from `matches` and `match_participants`:

  champion_role_stats  one champion in one role              ("Ahri mid: 120 games, 64 wins")
  matchup_stats        a champion vs. the enemy in its role  ("Ahri mid vs. Zed mid")
  synergy_stats        two teammates in different roles      ("Ahri mid + Lee Sin jungle")

Only raw counts are stored. Smoothing happens when the numbers are read, so tuning it never
needs a re-aggregation.

Everything is plain set-based SQL (INSERT ... SELECT): the database does the counting in one
pass per table instead of Python looping over matches. Each function runs inside the caller's
transaction and never commits, so a failure leaves the old stats untouched.
"""

from sqlalchemy import text
from sqlalchemy.orm import Session

from engine.riot.parse import NA_MATCH_PREFIX, RANKED_SOLO_QUEUE_ID

STAT_TABLES = ("champion_role_stats", "matchup_stats", "synergy_stats")

# Only ranked solo/duo games on North America count, even if something else ever got stored.
# The crawler already filters these out; this is the second line of defence.
_ONLY_RANKED_NA = (
    f"m.queue_id = {RANKED_SOLO_QUEUE_ID} AND starts_with(m.match_id, '{NA_MATCH_PREFIX}')"
)

# "Delete the patch's rows, then recompute them" makes a rebuild idempotent: running it twice
# gives identical rows, and matches that were removed or changed stop being counted.

_ROLE_STATS_SQL = text(
    f"""
    INSERT INTO champion_role_stats (patch, champion_id, role, games, wins)
    SELECT m.patch, p.champion_id, p.role, count(*), count(*) FILTER (WHERE p.win)
    FROM match_participants p
    JOIN matches m ON m.match_id = p.match_id
    WHERE m.patch = :patch AND {_ONLY_RANKED_NA}
    GROUP BY m.patch, p.champion_id, p.role
    """
)

# Join every participant (a) to the opposing participant in the same role (b). Each match
# therefore yields two ordered rows per lane: (blue vs red) and (red vs blue), and `a.win`
# counts the wins for the first champion of each pair.
#
# Mirror matches (the same champion on both sides of a lane) are left out: one side must win,
# but that says nothing about whether the champion is better than itself.
_MATCHUP_SQL = text(
    f"""
    INSERT INTO matchup_stats (patch, role, champion_id, opponent_id, games, wins)
    SELECT m.patch, a.role, a.champion_id, b.champion_id,
           count(*), count(*) FILTER (WHERE a.win)
    FROM match_participants a
    JOIN match_participants b
      ON b.match_id = a.match_id AND b.role = a.role AND b.team <> a.team
         AND b.champion_id <> a.champion_id
    JOIN matches m ON m.match_id = a.match_id
    WHERE m.patch = :patch AND {_ONLY_RANKED_NA}
    GROUP BY m.patch, a.role, a.champion_id, b.champion_id
    """
)

# Join every participant (a) to each teammate (b) in a different role. That gives ordered
# pairs, so every pair is stored in both directions. A team shares one result, so a.win is the
# result for the pair.
_SYNERGY_SQL = text(
    f"""
    INSERT INTO synergy_stats (patch, champion_id, role, ally_id, ally_role, games, wins)
    SELECT m.patch, a.champion_id, a.role, b.champion_id, b.role,
           count(*), count(*) FILTER (WHERE a.win)
    FROM match_participants a
    JOIN match_participants b
      ON b.match_id = a.match_id AND b.team = a.team AND b.role <> a.role
    JOIN matches m ON m.match_id = a.match_id
    WHERE m.patch = :patch AND {_ONLY_RANKED_NA}
    GROUP BY m.patch, a.champion_id, a.role, b.champion_id, b.role
    """
)

_INSERTS = {
    "champion_role_stats": _ROLE_STATS_SQL,
    "matchup_stats": _MATCHUP_SQL,
    "synergy_stats": _SYNERGY_SQL,
}


def _patch_sort_key(patch: str) -> tuple[int, ...]:
    # "15.10" must come after "15.9", which plain string sorting gets wrong.
    try:
        return tuple(int(part) for part in patch.split("."))
    except ValueError:
        return (-1,)


def patches_in_matches(session: Session) -> list[str]:
    """Every patch that has at least one stored match, oldest first."""
    patches = session.scalars(text("SELECT DISTINCT patch FROM matches")).all()
    return sorted(patches, key=lambda p: (_patch_sort_key(p), p))


def rebuild_patch_stats(session: Session, patch: str) -> dict[str, int]:
    """Recompute all three stat tables for one patch. Returns the row count of each table.

    The caller commits. A patch with no matches ends up with no rows.
    """
    counts: dict[str, int] = {}
    for table in STAT_TABLES:
        # `table` comes from the constant tuple above, never from user input.
        session.execute(text(f"DELETE FROM {table} WHERE patch = :patch"), {"patch": patch})
        result = session.execute(_INSERTS[table], {"patch": patch})
        counts[table] = result.rowcount
    return counts


def rebuild_all(session: Session) -> dict[str, dict[str, int]]:
    """Rebuild every patch that has matches. Returns {patch: {table: row count}}.

    Stats left over from a patch whose matches no longer exist are removed.
    """
    patches = patches_in_matches(session)
    for table in STAT_TABLES:
        session.execute(text(f"DELETE FROM {table} WHERE patch NOT IN (SELECT patch FROM matches)"))
    return {patch: rebuild_patch_stats(session, patch) for patch in patches}
