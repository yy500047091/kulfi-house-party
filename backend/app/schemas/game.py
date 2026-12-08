from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class RoomPhase(str, Enum):
    """Authoritative game state machine phases stored in Redis."""

    LOBBY = "LOBBY"
    QUESTION = "QUESTION"
    LOCKED = "LOCKED"
    REVEAL = "REVEAL"
    LEADERBOARD = "LEADERBOARD"
    ENDED = "ENDED"


class ChannelScope(str, Enum):
    """Logical routing scopes separating host admin, room broadcasts, and isolated submissions."""

    HOST_ADMIN = "host_admin"
    ROOM_BROADCAST = "room_broadcast"
    PLAYER_SUBMIT = "player_submit"


ParticipantRole = Literal["HOST_A", "HOST_B", "GUEST"]


class QuestionItem(BaseModel):
    """Canonical question representation stored inside Redis room deck."""

    id: str
    round_type: Literal["trivia", "know_us", "more_likely"] = "trivia"
    prompt: str
    options: list[str] = Field(..., min_length=2, max_length=6)
    correct_option: int | None = None
    explanation: str = ""
    theme_tag: str = "general"

    def to_public_dict(self, include_answer: bool = False) -> dict[str, Any]:
        """Serialize question safely; strip correct_option until REVEAL/LEADERBOARD."""
        payload: dict[str, Any] = {
            "id": self.id,
            "round_type": self.round_type,
            "prompt": self.prompt,
            "options": self.options,
            "theme_tag": self.theme_tag,
        }
        if include_answer:
            payload["correct_option"] = self.correct_option
            payload["explanation"] = self.explanation
        return payload


class GuestJoinRequest(BaseModel):
    """Zero-account guest join payload."""

    nickname: str = Field(..., min_length=1, max_length=24)
    avatar_emoji: str = Field(default="🥭", min_length=1, max_length=16)
    reconnect_token: str | None = None

    @field_validator("nickname")
    @classmethod
    def clean_nickname(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Nickname cannot be empty.")
        return cleaned


class GuestJoinResponse(BaseModel):
    """Persistent guest session credentials stored in browser localStorage."""

    room_code: str
    player_id: str
    nickname: str
    avatar_emoji: str
    reconnect_token: str
    score: int
    theme: str


class LeaderboardEntry(BaseModel):
    """Public player score entry pushed in STATE_SNAPSHOT and LEADERBOARD events."""

    player_id: str
    nickname: str
    avatar_emoji: str
    score: int
    connected: bool


HostAction = Literal[
    "START_GAME",
    "LOCK_QUESTION",
    "REVEAL_ANSWER",
    "SHOW_LEADERBOARD",
    "NEXT_QUESTION",
    "TRIGGER_MODIFIER",
    "HYPE_REACTION",
]


class HostCommandPayload(BaseModel):
    """Inbound host_admin WebSocket message from Partner A or Partner B."""

    scope: Literal["host_admin"]
    action: HostAction
    expected_version: int | None = Field(default=None, ge=1)
    question_duration_seconds: int | None = Field(default=None, ge=5, le=120)
    modifier: Literal["DOUBLE_POINTS", "COUPLE_VETO"] | None = None
    reaction_emoji: str | None = Field(default=None, max_length=16)


class PlayerSubmitPayload(BaseModel):
    """Inbound player_submit WebSocket message isolated per guest."""

    scope: Literal["player_submit"]
    action: Literal["SUBMIT_ANSWER"] = "SUBMIT_ANSWER"
    option_index: int = Field(..., ge=0, le=5)
    round_index: int | None = Field(default=None, ge=0)


class HeartbeatPayload(BaseModel):
    """Client/server heartbeat ping/pong."""

    type: Literal["PING", "PONG"]


class StateSnapshotPayload(BaseModel):
    """Complete Redis-hydrated snapshot sent immediately on WebSocket connect/reconnect."""

    type: Literal["STATE_SNAPSHOT"] = "STATE_SNAPSHOT"
    scope: Literal["room_broadcast"] = "room_broadcast"
    role: ParticipantRole
    participant_id: str
    room_code: str
    couple_name: str | None
    theme: str
    host_pass_enabled: bool
    phase: RoomPhase
    state_version: int
    round_index: int
    total_rounds: int
    server_now: datetime
    round_end_timestamp: datetime | None
    remaining_ms: int
    current_question: dict[str, Any] | None
    active_modifiers: dict[str, Any]
    scores: list[LeaderboardEntry]
    already_answered: bool
    my_answer: int | None = None
    reveal_data: dict[str, Any] | None = None
