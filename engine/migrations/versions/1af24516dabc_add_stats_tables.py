"""add stats tables

Revision ID: 1af24516dabc
Revises: 8005845ab0ec
Create Date: 2026-12-14 18:52:23.275987
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "1af24516dabc"
down_revision: str | None = "8005845ab0ec"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "champion_role_stats",
        sa.Column("patch", sa.String(length=16), nullable=False),
        sa.Column("champion_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("games", sa.Integer(), nullable=False),
        sa.Column("wins", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "role IN ('top', 'jungle', 'middle', 'bottom', 'support')",
            name="ck_champion_role_stats_role",
        ),
        sa.CheckConstraint("games >= 0", name="ck_champion_role_stats_games"),
        sa.CheckConstraint("wins >= 0 AND wins <= games", name="ck_champion_role_stats_wins"),
        sa.PrimaryKeyConstraint("patch", "champion_id", "role"),
    )
    op.create_index(
        "ix_champion_role_stats_patch_role", "champion_role_stats", ["patch", "role"], unique=False
    )
    op.create_table(
        "matchup_stats",
        sa.Column("patch", sa.String(length=16), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("champion_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("opponent_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("games", sa.Integer(), nullable=False),
        sa.Column("wins", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "role IN ('top', 'jungle', 'middle', 'bottom', 'support')", name="ck_matchup_stats_role"
        ),
        sa.CheckConstraint("games >= 0", name="ck_matchup_stats_games"),
        sa.CheckConstraint("wins >= 0 AND wins <= games", name="ck_matchup_stats_wins"),
        sa.PrimaryKeyConstraint("patch", "role", "champion_id", "opponent_id"),
    )
    op.create_index("ix_matchup_stats_patch_role", "matchup_stats", ["patch", "role"], unique=False)
    op.create_table(
        "synergy_stats",
        sa.Column("patch", sa.String(length=16), nullable=False),
        sa.Column("champion_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("ally_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("ally_role", sa.String(length=16), nullable=False),
        sa.Column("games", sa.Integer(), nullable=False),
        sa.Column("wins", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "ally_role IN ('top', 'jungle', 'middle', 'bottom', 'support')",
            name="ck_synergy_stats_ally_role",
        ),
        sa.CheckConstraint(
            "role IN ('top', 'jungle', 'middle', 'bottom', 'support')", name="ck_synergy_stats_role"
        ),
        sa.CheckConstraint("games >= 0", name="ck_synergy_stats_games"),
        sa.CheckConstraint("role <> ally_role", name="ck_synergy_stats_different_roles"),
        sa.CheckConstraint("wins >= 0 AND wins <= games", name="ck_synergy_stats_wins"),
        sa.PrimaryKeyConstraint("patch", "champion_id", "role", "ally_id", "ally_role"),
    )
    op.create_index("ix_synergy_stats_patch_role", "synergy_stats", ["patch", "role"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_synergy_stats_patch_role", table_name="synergy_stats")
    op.drop_table("synergy_stats")
    op.drop_index("ix_matchup_stats_patch_role", table_name="matchup_stats")
    op.drop_table("matchup_stats")
    op.drop_index("ix_champion_role_stats_patch_role", table_name="champion_role_stats")
    op.drop_table("champion_role_stats")
