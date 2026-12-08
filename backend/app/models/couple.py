import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class CoupleStatus(str, enum.Enum):
    """Lifecycle states of a couple pairing."""

    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    UNPAIRED = "UNPAIRED"


class User(Base, TimestampMixin):
    """Registered adult host user eligible to pair as a couple and co-host rooms."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    display_name: Mapped[str] = mapped_column(String(60), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    avatar_emoji: Mapped[str] = mapped_column(String(16), default="🍨", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Couple(Base, TimestampMixin):
    """Represents a paired (or pending/archived) couple link between two users."""

    __tablename__ = "couples"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    partner_a_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    partner_b_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    status: Mapped[CoupleStatus] = mapped_column(
        Enum(CoupleStatus, name="couple_status", native_enum=True),
        default=CoupleStatus.PENDING,
        nullable=False,
        index=True,
    )
    invite_code: Mapped[str | None] = mapped_column(
        String(6),
        unique=True,
        index=True,
        nullable=True,
    )
    invite_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    couple_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    profile_traits: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
        nullable=False,
    )
    paired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    unpaired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    unpaired_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    active_room_code: Mapped[str | None] = mapped_column(String(8), nullable=True)

    partner_a: Mapped[User] = relationship("User", foreign_keys=[partner_a_id], lazy="selectin")
    partner_b: Mapped[User | None] = relationship("User", foreign_keys=[partner_b_id], lazy="selectin")

    __table_args__ = (
        CheckConstraint("partner_a_id <> partner_b_id", name="distinct_partners"),
        Index(
            "uq_couples_active_partner_a",
            "partner_a_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "uq_couples_active_partner_b",
            "partner_b_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )


class CoupleHistoryArchive(Base, TimestampMixin):
    """Immutable archive created on explicit unpair so history is preserved without lockouts."""

    __tablename__ = "couple_history_archives"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    couple_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("couples.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    partner_a_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    partner_b_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    initiated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    paired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    unpaired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    summary_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
        nullable=False,
    )
