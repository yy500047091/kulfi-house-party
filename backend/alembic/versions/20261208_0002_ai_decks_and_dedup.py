"""Add party_decks and couple_question_history tables for AI deck caching and anti-fatigue dedup.

Revision ID: 20261208_0002
Revises: 20261208_0001
Create Date: 2026-12-08 17:50:00.000000+00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261208_0002"
down_revision: Union[str, None] = "20261208_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "party_decks",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("couple_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("prompt_hash", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("model_name", sa.String(length=80), nullable=False),
        sa.Column(
            "traits_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "questions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("attached_room_code", sa.String(length=8), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["couple_id"],
            ["couples.id"],
            name=op.f("fk_party_decks_couple_id_couples"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_party_decks")),
        sa.UniqueConstraint("couple_id", "prompt_hash", name="uq_party_decks_couple_prompt_hash"),
    )
    op.create_index(op.f("ix_party_decks_couple_id"), "party_decks", ["couple_id"], unique=False)
    op.create_index(op.f("ix_party_decks_prompt_hash"), "party_decks", ["prompt_hash"], unique=False)

    op.create_table(
        "couple_question_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("couple_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("theme_tag", sa.String(length=80), nullable=False),
        sa.Column("question_hash", sa.String(length=64), nullable=False),
        sa.Column("prompt_preview", sa.String(length=200), nullable=False),
        sa.Column("served_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["couple_id"],
            ["couples.id"],
            name=op.f("fk_couple_question_history_couple_id_couples"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_couple_question_history")),
        sa.UniqueConstraint(
            "couple_id",
            "question_hash",
            name="uq_couple_question_history_couple_qhash",
        ),
    )
    op.create_index(
        op.f("ix_couple_question_history_couple_id"),
        "couple_question_history",
        ["couple_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_couple_question_history_question_hash"),
        "couple_question_history",
        ["question_hash"],
        unique=False,
    )
    op.create_index(
        op.f("ix_couple_question_history_theme_tag"),
        "couple_question_history",
        ["theme_tag"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_couple_question_history_theme_tag"), table_name="couple_question_history")
    op.drop_index(op.f("ix_couple_question_history_question_hash"), table_name="couple_question_history")
    op.drop_index(op.f("ix_couple_question_history_couple_id"), table_name="couple_question_history")
    op.drop_table("couple_question_history")

    op.drop_index(op.f("ix_party_decks_prompt_hash"), table_name="party_decks")
    op.drop_index(op.f("ix_party_decks_couple_id"), table_name="party_decks")
    op.drop_table("party_decks")
