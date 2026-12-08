"""Initial schema for users, couples, and couple history archives.

Revision ID: 20261208_0001
Revises:
Create Date: 2026-12-08 16:30:00.000000+00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261208_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    couple_status_enum = postgresql.ENUM(
        "PENDING",
        "ACTIVE",
        "UNPAIRED",
        name="couple_status",
        create_type=False,
    )
    couple_status_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("display_name", sa.String(length=60), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("avatar_emoji", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    op.create_table(
        "couples",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("partner_a_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("partner_b_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", couple_status_enum, nullable=False),
        sa.Column("invite_code", sa.String(length=6), nullable=True),
        sa.Column("invite_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("couple_name", sa.String(length=100), nullable=True),
        sa.Column(
            "profile_traits",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("paired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unpaired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unpaired_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("active_room_code", sa.String(length=8), nullable=True),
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
        sa.CheckConstraint("partner_a_id <> partner_b_id", name=op.f("ck_couples_distinct_partners")),
        sa.ForeignKeyConstraint(
            ["partner_a_id"],
            ["users.id"],
            name=op.f("fk_couples_partner_a_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["partner_b_id"],
            ["users.id"],
            name=op.f("fk_couples_partner_b_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["unpaired_by_user_id"],
            ["users.id"],
            name=op.f("fk_couples_unpaired_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_couples")),
    )
    op.create_index(op.f("ix_couples_invite_code"), "couples", ["invite_code"], unique=True)
    op.create_index(op.f("ix_couples_partner_a_id"), "couples", ["partner_a_id"], unique=False)
    op.create_index(op.f("ix_couples_partner_b_id"), "couples", ["partner_b_id"], unique=False)
    op.create_index(op.f("ix_couples_status"), "couples", ["status"], unique=False)
    op.create_index(
        "uq_couples_active_partner_a",
        "couples",
        ["partner_a_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "uq_couples_active_partner_b",
        "couples",
        ["partner_b_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )

    op.create_table(
        "couple_history_archives",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("couple_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("partner_a_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("partner_b_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("initiated_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column("paired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unpaired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "summary_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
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
            name=op.f("fk_couple_history_archives_couple_id_couples"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["initiated_by_user_id"],
            ["users.id"],
            name=op.f("fk_couple_history_archives_initiated_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["partner_a_id"],
            ["users.id"],
            name=op.f("fk_couple_history_archives_partner_a_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["partner_b_id"],
            ["users.id"],
            name=op.f("fk_couple_history_archives_partner_b_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_couple_history_archives")),
    )
    op.create_index(
        op.f("ix_couple_history_archives_couple_id"),
        "couple_history_archives",
        ["couple_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_couple_history_archives_partner_a_id"),
        "couple_history_archives",
        ["partner_a_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_couple_history_archives_partner_b_id"),
        "couple_history_archives",
        ["partner_b_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_couple_history_archives_partner_b_id"), table_name="couple_history_archives")
    op.drop_index(op.f("ix_couple_history_archives_partner_a_id"), table_name="couple_history_archives")
    op.drop_index(op.f("ix_couple_history_archives_couple_id"), table_name="couple_history_archives")
    op.drop_table("couple_history_archives")

    op.drop_index("uq_couples_active_partner_b", table_name="couples")
    op.drop_index("uq_couples_active_partner_a", table_name="couples")
    op.drop_index(op.f("ix_couples_status"), table_name="couples")
    op.drop_index(op.f("ix_couples_partner_b_id"), table_name="couples")
    op.drop_index(op.f("ix_couples_partner_a_id"), table_name="couples")
    op.drop_index(op.f("ix_couples_invite_code"), table_name="couples")
    op.drop_table("couples")

    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_table("users")

    sa.Enum("PENDING", "ACTIVE", "UNPAIRED", name="couple_status").drop(op.get_bind(), checkfirst=True)
