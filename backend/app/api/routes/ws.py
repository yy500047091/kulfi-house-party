import asyncio
import contextlib
from typing import Any

import orjson
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.api.deps import RedisDep
from app.core.config import get_settings
from app.core.security import decode_access_token, utc_now
from app.schemas.game import HostCommandPayload, PlayerSubmitPayload
from app.services.couple_service import DomainError
from app.services.game_engine import GameEngine

router = APIRouter(tags=["WebSockets"])


async def _send_json_locked(
    websocket: WebSocket,
    lock: asyncio.Lock,
    payload: dict[str, Any] | str,
) -> None:
    """Serialize frame writes per WebSocket connection to prevent concurrent write contention."""
    text_data = payload if isinstance(payload, str) else orjson.dumps(payload).decode("utf-8")
    async with lock:
        await websocket.send_text(text_data)


@router.websocket("/api/v1/ws/rooms/{room_code}")
async def room_websocket_gateway(
    websocket: WebSocket,
    room_code: str,
    redis: RedisDep,
    reconnect_token: str | None = Query(default=None),
    token: str | None = Query(default=None),
) -> None:
    """Resilient scoped WebSocket gateway backed by Redis state + Pub/Sub."""
    normalized_code = room_code.strip().upper()
    jwt_user_id: str | None = None
    if token:
        try:
            jwt_user_id = str(decode_access_token(token))
        except ValueError:
            jwt_user_id = None

    participant = await GameEngine.resolve_ws_participant(
        redis=redis,
        room_code=normalized_code,
        reconnect_token=reconnect_token,
        jwt_user_id=jwt_user_id,
    )
    if participant is None:
        await websocket.close(code=4403, reason="Invalid room code or credentials.")
        return

    role, participant_id, _ = participant
    await websocket.accept()

    send_lock = asyncio.Lock()
    settings = get_settings()

    if role == "GUEST":
        await redis.set_player_connected(
            normalized_code,
            participant_id,
            connected=True,
            last_seen_at=utc_now().isoformat(),
        )

    # Hydrate client immediately from Redis in a single STATE_SNAPSHOT payload
    snapshot = await GameEngine.build_state_snapshot(redis, normalized_code, role, participant_id)
    if snapshot is None:
        await websocket.close(code=4404, reason="Room expired.")
        return
    await _send_json_locked(websocket, send_lock, snapshot.model_dump_json())

    async def pubsub_listener() -> None:
        async with redis.subscribe_room(normalized_code) as pubsub:
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                raw_data = message.get("data")
                if raw_data is None:
                    continue
                text_payload = (
                    raw_data.decode("utf-8") if isinstance(raw_data, bytes) else str(raw_data)
                )
                await _send_json_locked(websocket, send_lock, text_payload)

    async def heartbeat_sender() -> None:
        while True:
            await asyncio.sleep(settings.ws_heartbeat_interval_seconds)
            await _send_json_locked(
                websocket,
                send_lock,
                {
                    "scope": "room_broadcast",
                    "type": "PING",
                    "server_now": utc_now().isoformat(),
                },
            )

    pubsub_task = asyncio.create_task(pubsub_listener())
    heartbeat_task = asyncio.create_task(heartbeat_sender())

    try:
        while True:
            raw_text = await websocket.receive_text()
            try:
                data = orjson.loads(raw_text)
            except orjson.JSONDecodeError:
                await _send_json_locked(
                    websocket,
                    send_lock,
                    {
                        "type": "ERROR",
                        "code": "INVALID_JSON",
                        "detail": "Malformed JSON payload.",
                    },
                )
                continue

            if not isinstance(data, dict):
                await _send_json_locked(
                    websocket,
                    send_lock,
                    {
                        "type": "ERROR",
                        "code": "INVALID_PAYLOAD",
                        "detail": "Message payload must be a JSON object.",
                    },
                )
                continue

            msg_type = data.get("type")
            if msg_type == "PING":
                await _send_json_locked(
                    websocket,
                    send_lock,
                    {
                        "scope": "room_broadcast",
                        "type": "PONG",
                        "server_now": utc_now().isoformat(),
                    },
                )
                continue
            if msg_type == "PONG":
                if role == "GUEST":
                    await redis.set_player_connected(
                        normalized_code,
                        participant_id,
                        connected=True,
                        last_seen_at=utc_now().isoformat(),
                    )
                continue

            scope = data.get("scope")

            try:
                if scope == "host_admin":
                    if role not in ("HOST_A", "HOST_B"):
                        await _send_json_locked(
                            websocket,
                            send_lock,
                            {
                                "scope": "host_admin",
                                "type": "ERROR",
                                "code": "FORBIDDEN_SCOPE",
                                "detail": "Only paired co-hosts may issue host_admin commands.",
                            },
                        )
                        continue
                    cmd = HostCommandPayload(**data)
                    ack = await GameEngine.execute_host_command(
                        redis=redis,
                        room_code=normalized_code,
                        actor_id=participant_id,
                        role=role,
                        cmd=cmd,
                    )
                    await _send_json_locked(websocket, send_lock, ack)

                elif scope == "player_submit":
                    if role != "GUEST":
                        await _send_json_locked(
                            websocket,
                            send_lock,
                            {
                                "scope": "player_submit",
                                "type": "ERROR",
                                "code": "FORBIDDEN_SCOPE",
                                "detail": "Only guest players may submit round answers.",
                            },
                        )
                        continue
                    submission = PlayerSubmitPayload(**data)
                    result = await GameEngine.submit_player_answer(
                        redis=redis,
                        room_code=normalized_code,
                        player_id=participant_id,
                        payload=submission,
                    )
                    await _send_json_locked(websocket, send_lock, result)

                else:
                    await _send_json_locked(
                        websocket,
                        send_lock,
                        {
                            "type": "ERROR",
                            "code": "UNKNOWN_SCOPE",
                            "detail": "Inbound message must target 'host_admin' or 'player_submit'.",
                        },
                    )

            except ValidationError as exc:
                await _send_json_locked(
                    websocket,
                    send_lock,
                    {
                        "scope": scope or "room_broadcast",
                        "type": "ERROR",
                        "code": "VALIDATION_ERROR",
                        "detail": exc.errors(),
                    },
                )
            except DomainError as exc:
                await _send_json_locked(
                    websocket,
                    send_lock,
                    {
                        "scope": scope or "room_broadcast",
                        "type": "ERROR",
                        "code": "DOMAIN_ERROR",
                        "status_code": exc.status_code,
                        "detail": exc.detail,
                    },
                )

    except WebSocketDisconnect:
        pass
    finally:
        pubsub_task.cancel()
        heartbeat_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await pubsub_task
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await heartbeat_task
        if role == "GUEST":
            with contextlib.suppress(Exception):
                await redis.set_player_connected(
                    normalized_code,
                    participant_id,
                    connected=False,
                    last_seen_at=utc_now().isoformat(),
                )
