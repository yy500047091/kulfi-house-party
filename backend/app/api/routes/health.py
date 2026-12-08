from fastapi import APIRouter, HTTPException, status
from sqlalchemy import text

from app.api.deps import DbSessionDep, RedisDep

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("/live")
async def liveness() -> dict[str, str]:
    """Lightweight liveness probe confirming the FastAPI process is responsive."""
    return {"status": "alive"}


@router.get("/ready")
async def readiness(db: DbSessionDep, redis: RedisDep) -> dict[str, str]:
    """Readiness probe verifying both PostgreSQL and Redis connectivity."""
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"PostgreSQL readiness check failed: {exc}",
        ) from exc

    try:
        ok = await redis.ping()
        if not ok:
            raise RuntimeError("Redis ping returned False")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Redis readiness check failed: {exc}",
        ) from exc

    return {"status": "ready", "postgres": "ok", "redis": "ok"}
