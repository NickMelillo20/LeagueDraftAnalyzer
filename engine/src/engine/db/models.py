"""Database tables.

Static game data from Data Dragon (patches, champions) and the ranked match data
collected from the Riot API (players, match_queue, matches, participants, bans).
Stats tables (M4) hold raw counts per patch. Every table is declared once, in Python; Alembic turns
changes to these classes into migration files.
"""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from engine.db.base import Base


class Patch(Base):
    """A Data Dragon version we have synced, e.g. "15.24.1"."""

    __tablename__ = "patches"

    version: Mapped[str] = mapped_column(String(32), primary_key=True)
    # When we synced it. Used to find the newest patch: version strings don't sort
    # correctly as text ("15.10.1" < "15.9.1"), but timestamps do.
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Champion(Base):
    """One row per champion, refreshed on every Data Dragon sync."""

    __tablename__ = "champions"

    # Riot's numeric champion id (Data Dragon calls it "key"). Match data from the
    # Riot API refers to champions by this number, so it's our primary key.
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    # Data Dragon's string id, used in image and data URLs. Not always the display
    # name: Wukong's slug is "MonkeyKing", Kog'Maw's is "KogMaw".
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    # Class tags such as "Fighter" or "Mage". These are classes, not lanes:
    # lane data comes from real matches later.
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(32)), nullable=False)
    image_file: Mapped[str] = mapped_column(String(128), nullable=False)
    # The patch this row was last refreshed from.
    patch: Mapped[str] = mapped_column(ForeignKey("patches.version"), nullable=False)


# ---- Match data (M3) ---------------------------------------------------------
# One match = 10 participants (one per team and role) + up to 10 bans.
# Champion columns are plain integers, not foreign keys to `champions`: a match from
# a brand-new patch can contain a champion we haven't synced from Data Dragon yet,
# and we'd rather keep the match than reject it.

TEAMS = ("blue", "red")
ROLES = ("top", "jungle", "middle", "bottom", "support")
QUEUE_STATES = ("pending", "done", "skipped")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Player(Base):
    """A ranked player on the ladder (Emerald+). Riot identifies players by puuid."""

    __tablename__ = "players"

    puuid: Mapped[str] = mapped_column(String(100), primary_key=True)
    tier: Mapped[str] = mapped_column(String(16), nullable=False)
    # Master and above have no divisions; Riot reports them as "I".
    division: Mapped[str] = mapped_column(String(4), nullable=False)
    league_points: Mapped[int] = mapped_column(nullable=False)
    wins: Mapped[int] = mapped_column(nullable=False)
    losses: Mapped[int] = mapped_column(nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # NULL until we have listed this player's recent matches. Lets the crawl resume
    # after a restart and spread its effort across players.
    matches_crawled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MatchQueue(Base):
    """Every match id we have discovered, and whether its details are downloaded yet."""

    __tablename__ = "match_queue"
    __table_args__ = (
        CheckConstraint(_in_list("state", QUEUE_STATES), name="ck_match_queue_state"),
        Index("ix_match_queue_state", "state"),
    )

    match_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    # Why a match was not stored (wrong queue, remake, ...). NULL unless skipped.
    skip_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint(_in_list("winning_team", TEAMS), name="ck_matches_winning_team"),
        Index("ix_matches_patch", "patch"),
    )

    match_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # "MAJOR.MINOR", e.g. "15.24". Stats are computed per patch.
    patch: Mapped[str] = mapped_column(String(16), nullable=False)
    queue_id: Mapped[int] = mapped_column(nullable=False)
    game_creation: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_seconds: Mapped[int] = mapped_column(nullable=False)
    winning_team: Mapped[str] = mapped_column(String(8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MatchParticipant(Base):
    __tablename__ = "match_participants"
    __table_args__ = (
        CheckConstraint(_in_list("team", TEAMS), name="ck_match_participants_team"),
        CheckConstraint(_in_list("role", ROLES), name="ck_match_participants_role"),
        Index("ix_match_participants_champion_role", "champion_id", "role"),
        Index("ix_match_participants_puuid", "puuid"),
    )

    match_id: Mapped[str] = mapped_column(
        ForeignKey("matches.match_id", ondelete="CASCADE"), primary_key=True
    )
    team: Mapped[str] = mapped_column(String(8), primary_key=True)
    # One champion per role per team, so (match, team, role) identifies a participant.
    role: Mapped[str] = mapped_column(String(16), primary_key=True)
    puuid: Mapped[str] = mapped_column(String(100), nullable=False)
    champion_id: Mapped[int] = mapped_column(nullable=False)
    win: Mapped[bool] = mapped_column(nullable=False)


class MatchBan(Base):
    __tablename__ = "match_bans"
    __table_args__ = (CheckConstraint(_in_list("team", TEAMS), name="ck_match_bans_team"),)

    match_id: Mapped[str] = mapped_column(
        ForeignKey("matches.match_id", ondelete="CASCADE"), primary_key=True
    )
    # Riot numbers bans 1-10 in draft order.
    pick_turn: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    team: Mapped[str] = mapped_column(String(8), nullable=False)
    champion_id: Mapped[int] = mapped_column(nullable=False)


# ---- Stats (M4) ---------------------------------------------------------------
# Raw counts only: games and wins. Smoothing (Bayesian shrinkage toward 50%) happens
# when the numbers are read, so changing the smoothing never needs a re-aggregation.
# All three tables are rebuilt per patch from the match tables by engine.stats.aggregate.
# No foreign keys: a patch string here is just matches.patch, and champion ids may be
# newer than our last Data Dragon sync.


def _counts_ok(prefix: str) -> tuple[CheckConstraint, CheckConstraint]:
    return (
        CheckConstraint("games >= 0", name=f"ck_{prefix}_games"),
        CheckConstraint("wins >= 0 AND wins <= games", name=f"ck_{prefix}_wins"),
    )


class ChampionRoleStat(Base):
    """How one champion performs in one role on one patch."""

    __tablename__ = "champion_role_stats"
    __table_args__ = (
        *_counts_ok("champion_role_stats"),
        CheckConstraint(_in_list("role", ROLES), name="ck_champion_role_stats_role"),
        Index("ix_champion_role_stats_patch_role", "patch", "role"),
    )

    patch: Mapped[str] = mapped_column(String(16), primary_key=True)
    champion_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    role: Mapped[str] = mapped_column(String(16), primary_key=True)
    games: Mapped[int] = mapped_column(nullable=False)
    wins: Mapped[int] = mapped_column(nullable=False)


class MatchupStat(Base):
    """Lane matchups: `champion_id` against the opponent in the SAME role.

    One row per ordered pair: row (A vs B) holds A's wins, row (B vs A) holds B's wins,
    so the two rows of a pair always add up to `games`.
    """

    __tablename__ = "matchup_stats"
    __table_args__ = (
        *_counts_ok("matchup_stats"),
        CheckConstraint(_in_list("role", ROLES), name="ck_matchup_stats_role"),
        Index("ix_matchup_stats_patch_role", "patch", "role"),
    )

    patch: Mapped[str] = mapped_column(String(16), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), primary_key=True)
    champion_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    opponent_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    games: Mapped[int] = mapped_column(nullable=False)
    wins: Mapped[int] = mapped_column(nullable=False)


class SynergyStat(Base):
    """Pairs of teammates (same team, different roles), stored in both directions."""

    __tablename__ = "synergy_stats"
    __table_args__ = (
        *_counts_ok("synergy_stats"),
        CheckConstraint(_in_list("role", ROLES), name="ck_synergy_stats_role"),
        CheckConstraint(_in_list("ally_role", ROLES), name="ck_synergy_stats_ally_role"),
        CheckConstraint("role <> ally_role", name="ck_synergy_stats_different_roles"),
        Index("ix_synergy_stats_patch_role", "patch", "role"),
    )

    patch: Mapped[str] = mapped_column(String(16), primary_key=True)
    champion_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    role: Mapped[str] = mapped_column(String(16), primary_key=True)
    ally_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    ally_role: Mapped[str] = mapped_column(String(16), primary_key=True)
    games: Mapped[int] = mapped_column(nullable=False)
    wins: Mapped[int] = mapped_column(nullable=False)
