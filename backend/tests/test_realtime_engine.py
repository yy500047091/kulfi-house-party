import asyncio
import contextlib
import socket
from collections.abc import AsyncGenerator
from datetime import timedelta

import orjson
import pytest
import pytest_asyncio
import uvicorn
from httpx import AsyncClient
from websockets.asyncio.client import ClientConnection, connect as ws_connect

from app.core.security import utc_now
from app.main import app
from app.services.redis_manager import RedisManager


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest_asyncio.fixture
async def ws_server_url(client: AsyncClient) -> AsyncGenerator[str, None]:
    """Run FastAPI ASGI app on an ephemeral localhost port with test overrides active."""
    _ = client  # ensures db_session, test_redis, and dependency_overrides are initialized
    port = _get_free_port()
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        lifespan="off",
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())

    # Wait briefly until socket accepts TCP connections
    for _ in range(50):
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.close()
            await writer.wait_closed()
            break
        except OSError:
            await asyncio.sleep(0.05)

    try:
        yield f"ws://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, timeout=3.0)


async def _recv_until(
    ws: ClientConnection,
    predicate,
    timeout: float = 3.0,
) -> dict:
    """Read JSON frames from a WebSocket until predicate(msg) is True (ignoring heartbeats)."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError("Timed out waiting for matching WebSocket message.")
        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
        data = orjson.loads(raw)
        if predicate(data):
            return data


async def _setup_paired_room(client: AsyncClient) -> dict:
    """Register Partner A & B, pair them via 6-char invite, and create a Redis room."""
    resp_a = await client.post(
        "/api/v1/users",
        json={"display_name": "Aarav", "email": "aarav_ws@example.com", "avatar_emoji": "🔥"},
    )
    assert resp_a.status_code == 201
    user_a = resp_a.json()

    resp_b = await client.post(
        "/api/v1/users",
        json={"display_name": "Meera", "email": "meera_ws@example.com", "avatar_emoji": "✨"},
    )
    assert resp_b.status_code == 201
    user_b = resp_b.json()

    inv = await client.post(
        "/api/v1/couples/invite",
        json={"couple_name": "Aarav & Meera"},
        headers={"Authorization": f"Bearer {user_a['access_token']}"},
    )
    assert inv.status_code == 201
    code = inv.json()["invite_code"]

    join = await client.post(
        "/api/v1/couples/join",
        json={"invite_code": code},
        headers={"Authorization": f"Bearer {user_b['access_token']}"},
    )
    assert join.status_code == 200

    room_resp = await client.post(
        "/api/v1/rooms",
        json={"theme": "midnight_neon", "host_pass_enabled": True},
        headers={"Authorization": f"Bearer {user_a['access_token']}"},
    )
    assert room_resp.status_code == 201
    room_a = room_resp.json()

    host_b_session = await client.get(
        f"/api/v1/rooms/{room_a['room_code']}/host-session",
        headers={"Authorization": f"Bearer {user_b['access_token']}"},
    )
    assert host_b_session.status_code == 200
    room_b = host_b_session.json()

    return {
        "room_code": room_a["room_code"],
        "host_a_token": room_a["host_reconnect_token"],
        "host_b_token": room_b["host_reconnect_token"],
        "jwt_a": user_a["access_token"],
        "jwt_b": user_b["access_token"],
    }


@pytest.mark.asyncio
async def test_dual_host_simultaneous_click_race_prevention(
    client: AsyncClient,
    ws_server_url: str,
    test_redis: RedisManager,
) -> None:
    setup = await _setup_paired_room(client)
    room_code = setup["room_code"]

    url_a = f"{ws_server_url}/api/v1/ws/rooms/{room_code}?reconnect_token={setup['host_a_token']}"
    url_b = f"{ws_server_url}/api/v1/ws/rooms/{room_code}?reconnect_token={setup['host_b_token']}"

    async with ws_connect(url_a) as ws_a, ws_connect(url_b) as ws_b:
        snap_a = orjson.loads(await ws_a.recv())
        snap_b = orjson.loads(await ws_b.recv())
        assert snap_a["type"] == "STATE_SNAPSHOT"
        assert snap_a["role"] == "HOST_A"
        assert snap_b["role"] == "HOST_B"
        assert snap_a["state_version"] == 1

        # Host A starts the game (version 1 -> 2)
        await ws_a.send(
            orjson.dumps({"scope": "host_admin", "action": "START_GAME", "expected_version": 1}).decode()
        )
        ack_start = await _recv_until(ws_a, lambda m: m.get("type") == "COMMAND_ACK")
        assert ack_start["applied"] is True
        assert ack_start["state_version"] == 2
        await _recv_until(ws_b, lambda m: m.get("type") == "GAME_STATE_UPDATED" and m.get("state_version") == 2)

        # Host B reveals answer (version 2 -> 3)
        await ws_b.send(
            orjson.dumps({"scope": "host_admin", "action": "REVEAL_ANSWER", "expected_version": 2}).decode()
        )
        ack_rev = await _recv_until(ws_b, lambda m: m.get("type") == "COMMAND_ACK")
        assert ack_rev["applied"] is True
        assert ack_rev["state_version"] == 3
        await _recv_until(ws_a, lambda m: m.get("type") == "GAME_STATE_UPDATED" and m.get("state_version") == 3)

        # Simultaneous click race: BOTH Partner A and Partner B tap NEXT_QUESTION at version 3!
        cmd_payload = orjson.dumps(
            {"scope": "host_admin", "action": "NEXT_QUESTION", "expected_version": 3}
        ).decode()

        await asyncio.gather(ws_a.send(cmd_payload), ws_b.send(cmd_payload))

        ack_a, ack_b = await asyncio.gather(
            _recv_until(ws_a, lambda m: m.get("type") == "COMMAND_ACK" and m.get("action") == "NEXT_QUESTION"),
            _recv_until(ws_b, lambda m: m.get("type") == "COMMAND_ACK" and m.get("action") == "NEXT_QUESTION"),
        )

        applied_flags = sorted([ack_a["applied"], ack_b["applied"]])
        idempotent_flags = sorted([ack_a["idempotent"], ack_b["idempotent"]])
        assert applied_flags == [False, True]
        assert idempotent_flags == [False, True]
        assert ack_a["state_version"] == 4
        assert ack_b["state_version"] == 4
        assert ack_a["round_index"] == 1
        assert ack_b["round_index"] == 1

        # Verify authoritative Redis state moved strictly ONCE from round 0 -> round 1
        state = await test_redis.get_room_state(room_code)
        assert state is not None
        assert state["state_version"] == 4
        assert state["round_index"] == 1
        assert state["phase"] == "QUESTION"


@pytest.mark.asyncio
async def test_mid_question_disconnect_and_redis_snapshot_recovery(
    client: AsyncClient,
    ws_server_url: str,
    test_redis: RedisManager,
) -> None:
    setup = await _setup_paired_room(client)
    room_code = setup["room_code"]

    # Zero-account guest join
    guest_join = await client.post(
        f"/api/v1/rooms/{room_code}/join",
        json={"nickname": "Rohan", "avatar_emoji": "🥭"},
    )
    assert guest_join.status_code == 200
    guest = guest_join.json()
    reconnect_token = guest["reconnect_token"]

    host_url = f"{ws_server_url}/api/v1/ws/rooms/{room_code}?reconnect_token={setup['host_a_token']}"
    guest_url = f"{ws_server_url}/api/v1/ws/rooms/{room_code}?reconnect_token={reconnect_token}"

    async with ws_connect(host_url) as ws_host:
        orjson.loads(await ws_host.recv())  # initial host snapshot

        # Start question with 20s timer
        await ws_host.send(
            orjson.dumps(
                {
                    "scope": "host_admin",
                    "action": "START_GAME",
                    "expected_version": 1,
                    "question_duration_seconds": 20,
                }
            ).decode()
        )
        await _recv_until(ws_host, lambda m: m.get("type") == "COMMAND_ACK")

        # Guest connects mid-question, checks correct_option is hidden, submits answer, then drops
        async with ws_connect(guest_url) as ws_guest:
            first_snap = orjson.loads(await ws_guest.recv())
            assert first_snap["type"] == "STATE_SNAPSHOT"
            assert first_snap["phase"] == "QUESTION"
            assert first_snap["already_answered"] is False
            assert "correct_option" not in first_snap["current_question"]
            assert 0 < first_snap["remaining_ms"] <= 20000

            await ws_guest.send(
                orjson.dumps({"scope": "player_submit", "option_index": 0}).decode()
            )
            accepted = await _recv_until(ws_guest, lambda m: m.get("type") == "ANSWER_ACCEPTED")
            assert accepted["round_index"] == 0
            assert accepted["option_index"] == 0

        # Brief yield so server processes disconnect cleanup into Redis
        await asyncio.sleep(0.05)
        player_after_drop = await test_redis.get_player(room_code, guest["player_id"])
        assert player_after_drop is not None
        assert player_after_drop["connected"] is False

        # Guest reconnects (e.g., Wi-Fi -> 4G switch) using persisted reconnect_token
        async with ws_connect(guest_url) as ws_guest_reconnected:
            recovered_snap = orjson.loads(await ws_guest_reconnected.recv())
            assert recovered_snap["type"] == "STATE_SNAPSHOT"
            assert recovered_snap["role"] == "GUEST"
            assert recovered_snap["phase"] == "QUESTION"
            assert recovered_snap["already_answered"] is True
            assert recovered_snap["my_answer"] == 0
            assert 0 < recovered_snap["remaining_ms"] <= 20000
            assert len(recovered_snap["scores"]) == 1
            assert recovered_snap["scores"][0]["nickname"] == "Rohan"

            # Host reveals answer -> guest earns speed-weighted score (500..1000)
            await ws_host.send(
                orjson.dumps({"scope": "host_admin", "action": "REVEAL_ANSWER", "expected_version": 2}).decode()
            )
            reveal_evt = await _recv_until(
                ws_guest_reconnected,
                lambda m: m.get("type") == "GAME_STATE_UPDATED" and m.get("phase") == "REVEAL",
            )
            assert reveal_evt["scores"][0]["score"] >= 500
            assert reveal_evt["reveal_data"]["correct_option"] == 0


@pytest.mark.asyncio
async def test_late_answer_rejection_past_round_end_timestamp(
    client: AsyncClient,
    ws_server_url: str,
    test_redis: RedisManager,
) -> None:
    setup = await _setup_paired_room(client)
    room_code = setup["room_code"]

    guest_join = await client.post(
        f"/api/v1/rooms/{room_code}/join",
        json={"nickname": "LateLarry", "avatar_emoji": "🐢"},
    )
    assert guest_join.status_code == 200
    guest = guest_join.json()

    host_url = f"{ws_server_url}/api/v1/ws/rooms/{room_code}?reconnect_token={setup['host_a_token']}"
    guest_url = f"{ws_server_url}/api/v1/ws/rooms/{room_code}?reconnect_token={guest['reconnect_token']}"

    async with ws_connect(host_url) as ws_host, ws_connect(guest_url) as ws_guest:
        await ws_host.recv()
        await ws_guest.recv()

        await ws_host.send(
            orjson.dumps({"scope": "host_admin", "action": "START_GAME", "expected_version": 1}).decode()
        )
        await _recv_until(ws_guest, lambda m: m.get("type") == "GAME_STATE_UPDATED" and m.get("phase") == "QUESTION")

        # Simulate expired deadline in Redis while room is still in QUESTION phase
        state = await test_redis.get_room_state(room_code)
        assert state is not None
        state["round_end_timestamp"] = (utc_now() - timedelta(seconds=2)).isoformat()
        await test_redis.set_room_state(room_code, state)

        # Guest submits past server UTC deadline -> must be rejected
        await ws_guest.send(
            orjson.dumps({"scope": "player_submit", "option_index": 0}).decode()
        )
        err = await _recv_until(ws_guest, lambda m: m.get("type") == "ERROR")
        assert err["scope"] == "player_submit"
        assert err["code"] == "ROUND_EXPIRED"

        # Confirm zero answers recorded in Redis and score stays 0
        answers = await test_redis.get_round_answers(room_code, 0)
        assert answers == {}


@pytest.mark.asyncio
async def test_scoped_channel_isolation_and_heartbeat(
    client: AsyncClient,
    ws_server_url: str,
) -> None:
    setup = await _setup_paired_room(client)
    room_code = setup["room_code"]

    guest_join = await client.post(
        f"/api/v1/rooms/{room_code}/join",
        json={"nickname": "SneakyGuest"},
    )
    guest_token = guest_join.json()["reconnect_token"]

    host_url = f"{ws_server_url}/api/v1/ws/rooms/{room_code}?token={setup['jwt_b']}"
    guest_url = f"{ws_server_url}/api/v1/ws/rooms/{room_code}?reconnect_token={guest_token}"

    async with ws_connect(host_url) as ws_host, ws_connect(guest_url) as ws_guest:
        host_snap = orjson.loads(await ws_host.recv())
        assert host_snap["role"] == "HOST_B"
        await ws_guest.recv()

        # Guest cannot call host_admin scope
        await ws_guest.send(
            orjson.dumps({"scope": "host_admin", "action": "START_GAME"}).decode()
        )
        guest_err = await _recv_until(ws_guest, lambda m: m.get("type") == "ERROR")
        assert guest_err["code"] == "FORBIDDEN_SCOPE"

        # Host cannot submit guest answers on player_submit scope
        await ws_host.send(
            orjson.dumps({"scope": "player_submit", "option_index": 0}).decode()
        )
        host_err = await _recv_until(ws_host, lambda m: m.get("type") == "ERROR")
        assert host_err["code"] == "FORBIDDEN_SCOPE"

        # Ping/Pong heartbeat check
        await ws_guest.send(orjson.dumps({"type": "PING"}).decode())
        pong = await _recv_until(ws_guest, lambda m: m.get("type") == "PONG")
        assert "server_now" in pong
