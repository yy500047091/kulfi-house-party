from fastapi import APIRouter, HTTPException, status

from app.api.deps import ActiveCoupleDep, CurrentUserDep, DbSessionDep, RedisDep
from app.schemas.couple import (
    RoomCreateRequest,
    RoomCreateResponse,
    RoomPublicSummaryResponse,
)
from app.schemas.game import GuestJoinRequest, GuestJoinResponse
from app.services.couple_service import CoupleService
from app.services.game_engine import GameEngine

router = APIRouter(prefix="/rooms", tags=["Rooms"])


@router.post("", response_model=RoomCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_party_room(
    payload: RoomCreateRequest,
    current_user: CurrentUserDep,
    couple: ActiveCoupleDep,
    db: DbSessionDep,
    redis: RedisDep,
) -> RoomCreateResponse:
    """Create a live Party Room in Redis. Restricted strictly to actively paired couples."""
    room_data = await CoupleService.create_party_room(db, redis, current_user, couple, payload)
    return RoomCreateResponse(**room_data)


@router.get("/{room_code}/host-session", response_model=RoomCreateResponse)
async def get_cohost_session(
    room_code: str,
    current_user: CurrentUserDep,
    couple: ActiveCoupleDep,
    redis: RedisDep,
) -> RoomCreateResponse:
    """Allow either partner of the hosting couple to retrieve their co-host reconnect token."""
    normalized = room_code.strip().upper()
    state = await redis.get_room_state(normalized)
    if state is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Room '{normalized}' does not exist or has expired.",
        )
    if str(couple.id) != str(state.get("couple_id")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a co-host of this party room.",
        )

    host_tokens: dict[str, str] = state.get("host_reconnect_tokens", {})
    token = host_tokens.get(str(current_user.id))
    if not token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Host reconnect token unavailable for this user.",
        )

    return RoomCreateResponse(
        room_code=state["room_code"],
        couple_id=couple.id,
        couple_name=state.get("couple_name"),
        theme=state.get("theme", "midnight_neon"),
        host_pass_enabled=bool(state.get("host_pass_enabled", False)),
        phase=state.get("phase", "LOBBY"),
        state_version=int(state.get("state_version", 1)),
        host_reconnect_token=token,
        ttl_seconds=14400,
        created_at=state["created_at"],
    )


@router.get("/{room_code}", response_model=RoomPublicSummaryResponse)
async def get_room_public_summary(room_code: str, redis: RedisDep) -> RoomPublicSummaryResponse:
    """Zero-account guest preview endpoint reading live room state directly from Redis."""
    normalized = room_code.strip().upper()
    state = await redis.get_room_state(normalized)
    if state is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Room '{normalized}' does not exist or has expired.",
        )

    player_count = await redis.get_player_count(normalized)
    return RoomPublicSummaryResponse(
        room_code=state["room_code"],
        couple_name=state.get("couple_name"),
        theme=state.get("theme", "midnight_neon"),
        phase=state.get("phase", "LOBBY"),
        player_count=player_count,
        joinable=state.get("phase") != "ENDED",
    )


@router.post("/{room_code}/join", response_model=GuestJoinResponse)
async def join_room_as_guest(
    room_code: str,
    payload: GuestJoinRequest,
    redis: RedisDep,
) -> GuestJoinResponse:
    """Zero-install guest join endpoint issuing a persistent reconnect_token in Redis."""
    return await GameEngine.join_guest(redis, room_code, payload)
