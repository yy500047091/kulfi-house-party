from uuid import UUID

from fastapi import APIRouter, status

from app.api.deps import ActiveCoupleDep, DbSessionDep, RedisDep
from app.schemas.deck import (
    CoupleQuestionHistoryResponse,
    DeckAttachResponse,
    DeckGenerateRequest,
    PartyDeckResponse,
)
from app.services.ai_deck_service import AIDeckService

router = APIRouter(prefix="/decks", tags=["AI Decks"])


@router.post("/generate", response_model=PartyDeckResponse, status_code=status.HTTP_201_CREATED)
async def generate_party_deck(
    payload: DeckGenerateRequest,
    couple: ActiveCoupleDep,
    db: DbSessionDep,
    redis: RedisDep,
) -> PartyDeckResponse:
    """Pre-generate or fetch a cached AI Party Deck tailored to the couple's profile."""
    return await AIDeckService.generate_or_get_deck(db, redis, couple, payload)


@router.get("/latest", response_model=PartyDeckResponse)
async def get_latest_party_deck(
    couple: ActiveCoupleDep,
    db: DbSessionDep,
) -> PartyDeckResponse:
    """Preview the couple's most recently generated Party Deck."""
    return await AIDeckService.get_latest_deck(db, couple.id)


@router.get("/history", response_model=list[CoupleQuestionHistoryResponse])
async def get_question_dedup_history(
    couple: ActiveCoupleDep,
    db: DbSessionDep,
) -> list[CoupleQuestionHistoryResponse]:
    """Inspect previously served theme tags & hashes enforced as anti-fatigue exclusions."""
    rows = await AIDeckService.list_question_history(db, couple.id)
    return [CoupleQuestionHistoryResponse.model_validate(r) for r in rows]


@router.post("/{deck_id}/attach/{room_code}", response_model=DeckAttachResponse)
async def attach_deck_to_party_room(
    deck_id: UUID,
    room_code: str,
    couple: ActiveCoupleDep,
    db: DbSessionDep,
    redis: RedisDep,
) -> DeckAttachResponse:
    """Attach a pre-generated deck to a live LOBBY room in Redis and record dedup history."""
    return await AIDeckService.attach_deck_to_room(db, redis, couple, deck_id, room_code)
