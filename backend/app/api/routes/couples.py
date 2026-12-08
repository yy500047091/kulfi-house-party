from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUserDep, DbSessionDep, RedisDep
from app.schemas.couple import (
    CoupleArchiveResponse,
    CoupleInviteCreateRequest,
    CoupleJoinRequest,
    CoupleResponse,
    CoupleUnpairRequest,
    CoupleUnpairResponse,
)
from app.services.couple_service import CoupleService

router = APIRouter(prefix="/couples", tags=["Couples"])


@router.post("/invite", response_model=CoupleResponse, status_code=status.HTTP_201_CREATED)
async def create_couple_invite(
    payload: CoupleInviteCreateRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> CoupleResponse:
    """Generate a 6-character invite code so a second partner can pair with this account."""
    couple = await CoupleService.create_couple_invite(db, current_user, payload)
    return CoupleResponse.model_validate(couple)


@router.post("/join", response_model=CoupleResponse)
async def join_couple(
    payload: CoupleJoinRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> CoupleResponse:
    """Accept a 6-character invite code and transition the couple to ACTIVE."""
    couple = await CoupleService.join_couple_by_code(db, current_user, payload.invite_code)
    return CoupleResponse.model_validate(couple)


@router.get("/me", response_model=CoupleResponse)
async def get_my_couple(current_user: CurrentUserDep, db: DbSessionDep) -> CoupleResponse:
    """Fetch the caller's current ACTIVE couple or pending invite."""
    couple = await CoupleService.get_current_or_pending_couple(db, current_user.id)
    if couple is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active or pending couple pairing found.",
        )
    return CoupleResponse.model_validate(couple)


@router.post("/unpair", response_model=CoupleUnpairResponse)
async def unpair_couple(
    payload: CoupleUnpairRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    redis: RedisDep,
) -> CoupleUnpairResponse:
    """Unilaterally unpair from an active couple, archive history, and free both accounts."""
    couple, archive = await CoupleService.unpair_couple(db, redis, current_user, payload)
    return CoupleUnpairResponse(
        couple=CoupleResponse.model_validate(couple),
        archive=CoupleArchiveResponse.model_validate(archive),
        message="Couple unpaired and history archived. Both accounts remain active and independent.",
    )


@router.get("/archives", response_model=list[CoupleArchiveResponse])
async def list_couple_archives(
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> list[CoupleArchiveResponse]:
    """List past archived pairings for the authenticated user."""
    archives = await CoupleService.list_archives(db, current_user.id)
    return [CoupleArchiveResponse.model_validate(item) for item in archives]
