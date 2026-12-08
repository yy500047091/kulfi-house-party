from fastapi import APIRouter, status

from app.api.deps import CurrentUserDep, DbSessionDep
from app.core.security import create_access_token
from app.schemas.couple import (
    UserAuthResponse,
    UserCreateRequest,
    UserResponse,
    UserSessionRequest,
)
from app.services.couple_service import CoupleService

router = APIRouter(prefix="/users", tags=["Users"])


@router.post("", response_model=UserAuthResponse, status_code=status.HTTP_201_CREATED)
async def register_user(payload: UserCreateRequest, db: DbSessionDep) -> UserAuthResponse:
    """Create a host user account and return a signed JWT bearer token."""
    user = await CoupleService.create_user(db, payload)
    token = create_access_token(user.id)
    return UserAuthResponse(user=UserResponse.model_validate(user), access_token=token)


@router.post("/session", response_model=UserAuthResponse)
async def create_user_session(payload: UserSessionRequest, db: DbSessionDep) -> UserAuthResponse:
    """Issue a fresh JWT session token for an existing registered host email."""
    user = await CoupleService.get_user_by_email(db, payload.email)
    token = create_access_token(user.id)
    return UserAuthResponse(user=UserResponse.model_validate(user), access_token=token)


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: CurrentUserDep) -> UserResponse:
    """Return the currently authenticated host user."""
    return UserResponse.model_validate(current_user)
