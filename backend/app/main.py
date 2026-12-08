from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import couples, decks, health, rooms, users, ws
from app.core.config import get_settings
from app.db.session import engine
from app.services.couple_service import DomainError
from app.services.redis_manager import redis_manager


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Manage Redis and PostgreSQL pool lifecycle cleanly across worker startup/shutdown."""
    await redis_manager.connect()
    try:
        yield
    finally:
        await redis_manager.close()
        await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Couple-Hosted Multiplayer Party & AI Trivia Engine",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(DomainError)
    async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    api_prefix = "/api/v1"
    app.include_router(health.router, prefix=api_prefix)
    app.include_router(users.router, prefix=api_prefix)
    app.include_router(couples.router, prefix=api_prefix)
    app.include_router(rooms.router, prefix=api_prefix)
    app.include_router(decks.router, prefix=api_prefix)
    app.include_router(ws.router)

    return app


app = create_app()
