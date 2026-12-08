from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.db.session import get_db_session
from app.models.couple import Couple, User
from app.services.couple_service import CoupleService
from app.services.redis_manager import RedisManager, redis_manager

bearer_scheme = HTTPBearer(auto_error=False)


def get_redis() -> RedisManager:
    """Provide the shared async RedisManager instance."""
    return redis_manager


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    """Authenticate an API caller via signed Bearer JWT and load their User row."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = decode_access_token(credentials.credentials)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account does not exist or is deactivated.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def require_active_couple(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> Couple:
    """Enforce that ONLY an actively paired couple can create or co-host a Party Room."""
    couple = await CoupleService.get_active_couple_for_user(db, current_user.id)
    if couple is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An active paired couple is required to create or co-host a Party Room.",
        )
    return couple


DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
RedisDep = Annotated[RedisManager, Depends(get_redis)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]
ActiveCoupleDep = Annotated[Couple, Depends(require_active_couple)]
