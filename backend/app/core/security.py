import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from jwt import InvalidTokenError

from app.core.config import get_settings

# Ambiguous characters (0/O, 1/I/L) are intentionally excluded for verbal & chat readability.
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ROOM_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ"
JWT_ALGORITHM = "HS256"


def utc_now() -> datetime:
    """Return timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


def generate_invite_code(length: int = 6) -> str:
    """Generate a cryptographically random 6-character couple invite code."""
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(length))


def generate_room_code(length: int = 4) -> str:
    """Generate a cryptographically random 4-letter Jackbox-style room code."""
    return "".join(secrets.choice(ROOM_CODE_ALPHABET) for _ in range(length))


def generate_reconnect_token() -> str:
    """Generate an opaque URL-safe reconnect token persisted in client localStorage."""
    return secrets.token_urlsafe(24)


def create_access_token(user_id: UUID, expires_minutes: int | None = None) -> str:
    """Mint a signed HS256 JWT identifying an authenticated user."""
    settings = get_settings()
    ttl = expires_minutes or settings.access_token_expire_minutes
    now = utc_now()
    payload = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl)).timestamp()),
        "type": "access",
    }
    return jwt.encode(payload, settings.secret_key, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> UUID:
    """Verify and decode a JWT access token into a user UUID."""
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[JWT_ALGORITHM])
    except InvalidTokenError as exc:
        raise ValueError("Invalid or expired authentication token") from exc

    sub = payload.get("sub")
    if not sub or payload.get("type") != "access":
        raise ValueError("Malformed authentication token payload")
    try:
        return UUID(sub)
    except ValueError as exc:
        raise ValueError("Invalid subject UUID in token") from exc
