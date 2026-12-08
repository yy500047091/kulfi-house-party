from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.security import (
    generate_invite_code,
    generate_reconnect_token,
    generate_room_code,
    utc_now,
)
from app.models.couple import Couple, CoupleHistoryArchive, CoupleStatus, User
from app.schemas.couple import (
    CoupleInviteCreateRequest,
    CoupleUnpairRequest,
    RoomCreateRequest,
    UserCreateRequest,
)
from app.services.redis_manager import RedisManager


class DomainError(Exception):
    """Base domain exception mapped to structured HTTP error responses."""

    status_code: int = 400

    def __init__(self, detail: str, status_code: int | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code


class NotFoundError(DomainError):
    status_code = 404


class ConflictError(DomainError):
    status_code = 409


class BadRequestError(DomainError):
    status_code = 400


class ForbiddenError(DomainError):
    status_code = 403


class CoupleService:
    """Transactional business logic for users, couple pairing, graceful unpair, and room gating."""

    @staticmethod
    async def create_user(session: AsyncSession, payload: UserCreateRequest) -> User:
        existing = await session.scalar(select(User).where(User.email == payload.email))
        if existing is not None:
            raise ConflictError("An account with this email already exists.")

        user = User(
            display_name=payload.display_name,
            email=payload.email,
            avatar_emoji=payload.avatar_emoji,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user

    @staticmethod
    async def get_user_by_email(session: AsyncSession, email: str) -> User:
        user = await session.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            raise NotFoundError("User account not found.")
        return user

    @staticmethod
    async def _load_couple(session: AsyncSession, couple_id: UUID) -> Couple:
        stmt = (
            select(Couple)
            .options(selectinload(Couple.partner_a), selectinload(Couple.partner_b))
            .where(Couple.id == couple_id)
            .execution_options(populate_existing=True)
        )
        couple = await session.scalar(stmt)
        if couple is None:
            raise NotFoundError("Couple record not found.")
        return couple

    @staticmethod
    async def get_active_couple_for_user(session: AsyncSession, user_id: UUID) -> Couple | None:
        stmt = (
            select(Couple)
            .options(selectinload(Couple.partner_a), selectinload(Couple.partner_b))
            .where(
                Couple.status == CoupleStatus.ACTIVE,
                or_(Couple.partner_a_id == user_id, Couple.partner_b_id == user_id),
            )
        )
        return await session.scalar(stmt)

    @staticmethod
    async def get_current_or_pending_couple(session: AsyncSession, user_id: UUID) -> Couple | None:
        """Return active couple first, otherwise the user's latest pending invite."""
        active = await CoupleService.get_active_couple_for_user(session, user_id)
        if active is not None:
            return active

        stmt = (
            select(Couple)
            .options(selectinload(Couple.partner_a), selectinload(Couple.partner_b))
            .where(
                Couple.status == CoupleStatus.PENDING,
                Couple.partner_a_id == user_id,
            )
            .order_by(Couple.created_at.desc())
        )
        return await session.scalar(stmt)

    @staticmethod
    async def create_couple_invite(
        session: AsyncSession,
        current_user: User,
        payload: CoupleInviteCreateRequest,
    ) -> Couple:
        # Lock the creator's user row to serialize concurrent invite/join attempts.
        await session.execute(
            select(User).where(User.id == current_user.id).with_for_update()
        )

        active = await CoupleService.get_active_couple_for_user(session, current_user.id)
        if active is not None:
            raise ConflictError(
                "You are already in an active couple. Unpair first before starting a new pairing."
            )

        # Remove unaccepted pending invites from this user so only one active code exists.
        await session.execute(
            delete(Couple).where(
                Couple.partner_a_id == current_user.id,
                Couple.status == CoupleStatus.PENDING,
            )
        )

        settings = get_settings()
        invite_code: str | None = None
        for _ in range(8):
            candidate = generate_invite_code(6)
            collision = await session.scalar(
                select(Couple.id).where(Couple.invite_code == candidate)
            )
            if collision is None:
                invite_code = candidate
                break

        if invite_code is None:
            raise DomainError("Unable to allocate a unique invite code; please retry.", 503)

        couple = Couple(
            partner_a_id=current_user.id,
            partner_b_id=None,
            status=CoupleStatus.PENDING,
            invite_code=invite_code,
            invite_expires_at=utc_now() + timedelta(hours=settings.couple_invite_ttl_hours),
            couple_name=payload.couple_name or f"{current_user.display_name} & Partner",
            profile_traits=payload.profile_traits.model_dump(),
        )
        session.add(couple)
        await session.commit()
        return await CoupleService._load_couple(session, couple.id)

    @staticmethod
    async def join_couple_by_code(
        session: AsyncSession,
        current_user: User,
        invite_code: str,
    ) -> Couple:
        normalized_code = invite_code.strip().upper()
        couple = await session.scalar(
            select(Couple)
            .where(
                Couple.invite_code == normalized_code,
                Couple.status == CoupleStatus.PENDING,
            )
            .with_for_update()
        )
        if couple is None:
            raise NotFoundError("Invalid or already redeemed couple invite code.")

        if couple.partner_a_id == current_user.id:
            raise BadRequestError("You cannot pair with your own invite code.")

        # Lock both user rows in deterministic UUID order to eliminate deadlocks.
        ordered_ids = sorted([couple.partner_a_id, current_user.id])
        await session.execute(
            select(User).where(User.id.in_(ordered_ids)).order_by(User.id).with_for_update()
        )

        now = utc_now()
        if couple.invite_expires_at is not None and couple.invite_expires_at <= now:
            couple.status = CoupleStatus.UNPAIRED
            couple.invite_code = None
            couple.unpaired_at = now
            await session.commit()
            raise BadRequestError("This invite code has expired. Ask your partner for a new one.")

        partner_a_active = await CoupleService.get_active_couple_for_user(
            session, couple.partner_a_id
        )
        if partner_a_active is not None:
            raise ConflictError("The inviting user has already paired with another partner.")

        joiner_active = await CoupleService.get_active_couple_for_user(session, current_user.id)
        if joiner_active is not None:
            raise ConflictError(
                "You are already in an active couple. Unpair first before joining a new couple."
            )

        # Clean up any unaccepted pending invites the joining partner had previously opened.
        await session.execute(
            delete(Couple).where(
                Couple.partner_a_id == current_user.id,
                Couple.status == CoupleStatus.PENDING,
            )
        )

        partner_a = await session.get(User, couple.partner_a_id)
        couple.partner_b_id = current_user.id
        couple.status = CoupleStatus.ACTIVE
        couple.paired_at = now
        couple.invite_code = None
        couple.invite_expires_at = None
        if couple.couple_name is None or couple.couple_name.endswith("& Partner"):
            partner_a_name = partner_a.display_name if partner_a else "Partner A"
            couple.couple_name = f"{partner_a_name} & {current_user.display_name}"

        await session.commit()
        return await CoupleService._load_couple(session, couple.id)

    @staticmethod
    async def unpair_couple(
        session: AsyncSession,
        redis: RedisManager,
        current_user: User,
        payload: CoupleUnpairRequest,
    ) -> tuple[Couple, CoupleHistoryArchive]:
        """Unilaterally unpair an active couple, archive metadata, and close any live room."""
        couple = await session.scalar(
            select(Couple)
            .where(
                Couple.status == CoupleStatus.ACTIVE,
                or_(
                    Couple.partner_a_id == current_user.id,
                    Couple.partner_b_id == current_user.id,
                ),
            )
            .with_for_update()
        )
        if couple is None:
            raise NotFoundError("No active couple pairing found to unpair.")

        now = utc_now()
        last_room_code = couple.active_room_code
        snapshot: dict[str, Any] = {
            "couple_name": couple.couple_name,
            "profile_traits": couple.profile_traits,
            "last_active_room_code": last_room_code,
        }

        couple.status = CoupleStatus.UNPAIRED
        couple.unpaired_at = now
        couple.unpaired_by_user_id = current_user.id
        couple.invite_code = None
        couple.invite_expires_at = None
        couple.active_room_code = None
        if payload.clear_traits:
            couple.profile_traits = {}

        archive = CoupleHistoryArchive(
            couple_id=couple.id,
            partner_a_id=couple.partner_a_id,
            partner_b_id=couple.partner_b_id,
            initiated_by_user_id=current_user.id,
            reason=payload.reason,
            paired_at=couple.paired_at,
            unpaired_at=now,
            summary_snapshot=snapshot,
        )
        session.add(archive)
        await session.commit()
        await session.refresh(archive)
        reloaded_couple = await CoupleService._load_couple(session, couple.id)

        if last_room_code:
            await redis.publish_room_event(
                last_room_code,
                {
                    "type": "ROOM_CLOSED",
                    "reason": "COUPLE_UNPAIRED",
                    "room_code": last_room_code,
                },
            )
            await redis.delete_room(last_room_code)

        return reloaded_couple, archive

    @staticmethod
    async def list_archives(
        session: AsyncSession,
        user_id: UUID,
    ) -> list[CoupleHistoryArchive]:
        stmt = (
            select(CoupleHistoryArchive)
            .where(
                or_(
                    CoupleHistoryArchive.partner_a_id == user_id,
                    CoupleHistoryArchive.partner_b_id == user_id,
                )
            )
            .order_by(CoupleHistoryArchive.unpaired_at.desc())
        )
        result = await session.scalars(stmt)
        return list(result.all())

    @staticmethod
    async def create_party_room(
        session: AsyncSession,
        redis: RedisManager,
        current_user: User,
        couple: Couple,
        payload: RoomCreateRequest,
    ) -> dict[str, Any]:
        """Create a couple-hosted room stored exclusively in Redis (zero in-memory state)."""
        if couple.status != CoupleStatus.ACTIVE or couple.partner_b_id is None:
            raise ForbiddenError("Only an active paired couple can host a Party Room.")

        settings = get_settings()
        now = utc_now()
        partner_a_token = generate_reconnect_token()
        partner_b_token = generate_reconnect_token()

        # If this couple already has an active room in Redis, clean it up before opening a new one.
        if couple.active_room_code:
            await redis.delete_room(couple.active_room_code)

        room_code: str | None = None
        initial_state: dict[str, Any] = {}
        for _ in range(10):
            candidate = generate_room_code(4)
            state_candidate = {
                "room_code": candidate,
                "couple_id": str(couple.id),
                "couple_name": couple.couple_name,
                "partner_a_id": str(couple.partner_a_id),
                "partner_b_id": str(couple.partner_b_id),
                "theme": payload.theme,
                "host_pass_enabled": payload.host_pass_enabled,
                "phase": "LOBBY",
                "state_version": 1,
                "round_index": 0,
                "round_end_timestamp": None,
                "active_modifiers": {"double_points": False, "veto_used": False},
                "host_reconnect_tokens": {
                    str(couple.partner_a_id): partner_a_token,
                    str(couple.partner_b_id): partner_b_token,
                },
                "created_at": now.isoformat(),
            }
            if await redis.create_room_state_if_absent(
                candidate,
                state_candidate,
                ttl_seconds=settings.room_state_ttl_seconds,
            ):
                room_code = candidate
                initial_state = state_candidate
                break

        if room_code is None:
            raise DomainError("Could not allocate a unique 4-letter room code.", 503)

        couple.active_room_code = room_code
        await session.commit()

        return {
            "room_code": room_code,
            "couple_id": couple.id,
            "couple_name": couple.couple_name,
            "theme": payload.theme,
            "host_pass_enabled": payload.host_pass_enabled,
            "phase": initial_state["phase"],
            "state_version": initial_state["state_version"],
            "host_reconnect_token": initial_state["host_reconnect_tokens"][str(current_user.id)],
            "ttl_seconds": settings.room_state_ttl_seconds,
            "created_at": now,
        }
