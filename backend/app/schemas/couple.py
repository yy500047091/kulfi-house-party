from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.couple import CoupleStatus


class UserCreateRequest(BaseModel):
    """Payload to register a new adult host account."""

    display_name: str = Field(..., min_length=2, max_length=60)
    email: EmailStr
    avatar_emoji: str = Field(default="🍨", min_length=1, max_length=16)

    @field_validator("display_name")
    @classmethod
    def strip_display_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Display name must contain at least 2 non-whitespace characters.")
        return cleaned

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class UserSessionRequest(BaseModel):
    """Lightweight email session login for returning hosts."""

    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class UserResponse(BaseModel):
    """Public user profile representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    email: EmailStr
    avatar_emoji: str
    is_active: bool
    created_at: datetime


class UserAuthResponse(BaseModel):
    """User creation/login response including signed JWT bearer token."""

    user: UserResponse
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class CoupleProfileTraits(BaseModel):
    """Traits used by the AI Party Deck generator (Milestone 3)."""

    humor_style: Literal["witty", "wholesome", "roast", "filmy"] = "witty"
    spice_level: Literal["clean", "mild", "spicy"] = "mild"
    shared_topics: list[str] = Field(default_factory=list, max_length=15)
    indian_pop_culture: bool = True


class CoupleInviteCreateRequest(BaseModel):
    """Payload to initiate a 6-character couple pairing invite."""

    couple_name: str | None = Field(default=None, max_length=100)
    profile_traits: CoupleProfileTraits = Field(default_factory=CoupleProfileTraits)


class CoupleJoinRequest(BaseModel):
    """Payload to accept a couple pairing invite using its 6-character code."""

    invite_code: str = Field(..., min_length=6, max_length=6)

    @field_validator("invite_code")
    @classmethod
    def normalize_invite_code(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) != 6 or not cleaned.isalnum():
            raise ValueError("Invite code must be exactly 6 alphanumeric characters.")
        return cleaned


class CoupleUnpairRequest(BaseModel):
    """Payload to gracefully unpair and archive shared couple history."""

    reason: str | None = Field(default=None, max_length=255)
    clear_traits: bool = False


class CouplePartnerSummary(BaseModel):
    """Minimal partner profile embedded inside couple responses."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    avatar_emoji: str


class CoupleResponse(BaseModel):
    """Detailed couple pairing status and metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: CoupleStatus
    couple_name: str | None
    invite_code: str | None
    invite_expires_at: datetime | None
    partner_a: CouplePartnerSummary
    partner_b: CouplePartnerSummary | None
    profile_traits: dict[str, Any]
    paired_at: datetime | None
    unpaired_at: datetime | None
    active_room_code: str | None
    created_at: datetime


class CoupleArchiveResponse(BaseModel):
    """Archived couple record returned after unpair."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    couple_id: UUID
    partner_a_id: UUID
    partner_b_id: UUID | None
    initiated_by_user_id: UUID | None
    reason: str | None
    paired_at: datetime | None
    unpaired_at: datetime
    summary_snapshot: dict[str, Any]
    created_at: datetime


class CoupleUnpairResponse(BaseModel):
    """Result returned when a couple explicitly unpairs."""

    couple: CoupleResponse
    archive: CoupleArchiveResponse
    message: str


class RoomCreateRequest(BaseModel):
    """Payload for an active paired couple to spin up a Party Room in Redis."""

    theme: Literal["midnight_neon", "bollywood_retro", "chai_lounge"] = "midnight_neon"
    host_pass_enabled: bool = False


class RoomCreateResponse(BaseModel):
    """Party Room metadata returned to the creating co-host."""

    room_code: str
    couple_id: UUID
    couple_name: str | None
    theme: str
    host_pass_enabled: bool
    phase: str
    state_version: int
    host_reconnect_token: str
    ttl_seconds: int
    created_at: datetime


class RoomPublicSummaryResponse(BaseModel):
    """Zero-account guest preview payload before joining a room."""

    room_code: str
    couple_name: str | None
    theme: str
    phase: str
    player_count: int
    joinable: bool
