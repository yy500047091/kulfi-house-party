from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.couple import CoupleProfileTraits
from app.schemas.game import QuestionItem


class AIGeneratedQuestion(BaseModel):
    """Strict Pydantic structured-output schema for an individual AI-generated question."""

    round_type: Literal["trivia", "know_us", "more_likely"]
    prompt: str = Field(..., min_length=10, max_length=240)
    options: list[str] = Field(..., min_length=4, max_length=4)
    correct_option: int | None = Field(default=None, ge=0, le=3)
    explanation: str = Field(..., min_length=5, max_length=240)
    theme_tag: str = Field(..., min_length=2, max_length=60)

    @model_validator(mode="after")
    def validate_answer_by_round_type(self) -> "AIGeneratedQuestion":
        if self.round_type in ("trivia", "know_us") and self.correct_option is None:
            raise ValueError(f"round_type='{self.round_type}' requires correct_option in 0..3.")
        if self.round_type == "more_likely":
            self.correct_option = None
        return self


class AIPartyDeckOutput(BaseModel):
    """Strict structured JSON deck returned by Gemini/OpenAI or deterministic fallback."""

    questions: list[AIGeneratedQuestion] = Field(..., min_length=3, max_length=10)


class DeckGenerateRequest(BaseModel):
    """Request payload to generate, cache, and optionally attach a custom AI Party Deck."""

    traits: CoupleProfileTraits | None = None
    past_answers: list[str] = Field(
        default_factory=list,
        max_length=12,
        description="Optional short snippets of past couple answers/inside jokes to personalize rounds.",
    )
    round_count: int = Field(default=6, ge=3, le=10)
    force_regenerate: bool = False
    room_code: str | None = Field(
        default=None,
        min_length=4,
        max_length=8,
        description="If provided, immediately attach the generated deck to this LOBBY room in Redis.",
    )


class PartyDeckResponse(BaseModel):
    """API representation of a pre-generated Party Deck."""

    deck_id: UUID
    couple_id: UUID
    prompt_hash: str
    provider: str
    model_name: str
    cache_hit: bool
    cache_tier: Literal["redis_l1", "postgres_l2", "fresh_generation"]
    excluded_themes_count: int
    attached_room_code: str | None = None
    questions: list[QuestionItem]
    created_at: datetime


class DeckAttachResponse(BaseModel):
    """Result of attaching a cached deck into a live Redis room before START_GAME."""

    room_code: str
    deck_id: UUID
    total_rounds: int
    recorded_history_count: int
    state_version: int


class CoupleQuestionHistoryResponse(BaseModel):
    """Anti-fatigue history entry preventing repeated themes across parties."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    couple_id: UUID
    theme_tag: str
    question_hash: str
    prompt_preview: str
    served_at: datetime
