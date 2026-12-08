import pytest
from httpx import AsyncClient


async def _register_user(
    client: AsyncClient,
    display_name: str,
    email: str,
    avatar_emoji: str = "🍨",
) -> dict:
    resp = await client.post(
        "/api/v1/users",
        json={
            "display_name": display_name,
            "email": email,
            "avatar_emoji": avatar_emoji,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_health_endpoints(client: AsyncClient) -> None:
    live = await client.get("/api/v1/health/live")
    assert live.status_code == 200
    assert live.json() == {"status": "alive"}

    ready = await client.get("/api/v1/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "postgres": "ok", "redis": "ok"}


@pytest.mark.asyncio
async def test_unpaired_user_cannot_create_party_room(client: AsyncClient) -> None:
    aarav = await _register_user(client, "Aarav", "aarav@example.com")
    resp = await client.post(
        "/api/v1/rooms",
        json={"theme": "midnight_neon", "host_pass_enabled": False},
        headers=_auth_headers(aarav["access_token"]),
    )
    assert resp.status_code == 403
    assert "active paired couple" in resp.json()["detail"].lower()


@pytest.mark.asyncio
async def test_couple_pairing_room_creation_and_guest_preview(client: AsyncClient) -> None:
    aarav = await _register_user(client, "Aarav", "aarav@example.com", "🔥")
    meera = await _register_user(client, "Meera", "meera@example.com", "✨")

    # 1. Partner A generates a 6-character invite code
    invite_resp = await client.post(
        "/api/v1/couples/invite",
        json={
            "couple_name": "Aarav & Meera",
            "profile_traits": {
                "humor_style": "filmy",
                "spice_level": "mild",
                "shared_topics": ["Bollywood", "Chai"],
                "indian_pop_culture": True,
            },
        },
        headers=_auth_headers(aarav["access_token"]),
    )
    assert invite_resp.status_code == 201, invite_resp.text
    invite_data = invite_resp.json()
    assert invite_data["status"] == "PENDING"
    invite_code = invite_data["invite_code"]
    assert invite_code is not None and len(invite_code) == 6

    # 2. Self-pairing must be rejected
    self_join = await client.post(
        "/api/v1/couples/join",
        json={"invite_code": invite_code},
        headers=_auth_headers(aarav["access_token"]),
    )
    assert self_join.status_code == 400

    # 3. Partner B redeems the invite code
    join_resp = await client.post(
        "/api/v1/couples/join",
        json={"invite_code": invite_code.lower()},
        headers=_auth_headers(meera["access_token"]),
    )
    assert join_resp.status_code == 200, join_resp.text
    couple_data = join_resp.json()
    assert couple_data["status"] == "ACTIVE"
    assert couple_data["invite_code"] is None
    assert couple_data["partner_a"]["id"] == aarav["user"]["id"]
    assert couple_data["partner_b"]["id"] == meera["user"]["id"]

    # 4. Paired couple can create a Party Room stored in Redis
    room_resp = await client.post(
        "/api/v1/rooms",
        json={"theme": "bollywood_retro", "host_pass_enabled": True},
        headers=_auth_headers(meera["access_token"]),
    )
    assert room_resp.status_code == 201, room_resp.text
    room = room_resp.json()
    assert len(room["room_code"]) == 4
    assert room["phase"] == "LOBBY"
    assert room["state_version"] == 1
    assert room["host_reconnect_token"]

    # 5. Unauthenticated single friend can preview room without creating an account
    guest_preview = await client.get(f"/api/v1/rooms/{room['room_code'].lower()}")
    assert guest_preview.status_code == 200, guest_preview.text
    preview_data = guest_preview.json()
    assert preview_data["room_code"] == room["room_code"]
    assert preview_data["couple_name"] == "Aarav & Meera"
    assert preview_data["theme"] == "bollywood_retro"
    assert preview_data["joinable"] is True


@pytest.mark.asyncio
async def test_unpair_archives_history_closes_room_and_frees_both_partners(
    client: AsyncClient,
) -> None:
    aarav = await _register_user(client, "Aarav", "aarav2@example.com")
    meera = await _register_user(client, "Meera", "meera2@example.com")
    kabir = await _register_user(client, "Kabir", "kabir@example.com")

    invite_resp = await client.post(
        "/api/v1/couples/invite",
        json={"couple_name": "Team Kulfi"},
        headers=_auth_headers(aarav["access_token"]),
    )
    code = invite_resp.json()["invite_code"]

    await client.post(
        "/api/v1/couples/join",
        json={"invite_code": code},
        headers=_auth_headers(meera["access_token"]),
    )

    # Create an active room before unpairing
    room_resp = await client.post(
        "/api/v1/rooms",
        json={"theme": "midnight_neon"},
        headers=_auth_headers(aarav["access_token"]),
    )
    room_code = room_resp.json()["room_code"]

    # Partner B unilaterally initiates Unpair & Archive
    unpair_resp = await client.post(
        "/api/v1/couples/unpair",
        json={"reason": "Taking space", "clear_traits": True},
        headers=_auth_headers(meera["access_token"]),
    )
    assert unpair_resp.status_code == 200, unpair_resp.text
    unpair_data = unpair_resp.json()
    assert unpair_data["couple"]["status"] == "UNPAIRED"
    assert unpair_data["archive"]["initiated_by_user_id"] == meera["user"]["id"]
    assert unpair_data["archive"]["summary_snapshot"]["last_active_room_code"] == room_code

    # Active Redis room is torn down on unpair
    room_after = await client.get(f"/api/v1/rooms/{room_code}")
    assert room_after.status_code == 404

    # Both partners can view archived history
    archives_a = await client.get("/api/v1/couples/archives", headers=_auth_headers(aarav["access_token"]))
    archives_b = await client.get("/api/v1/couples/archives", headers=_auth_headers(meera["access_token"]))
    assert len(archives_a.json()) == 1
    assert len(archives_b.json()) == 1

    # Neither partner is locked out: Aarav cannot host alone, but can pair with Kabir
    blocked_room = await client.post(
        "/api/v1/rooms",
        json={"theme": "midnight_neon"},
        headers=_auth_headers(aarav["access_token"]),
    )
    assert blocked_room.status_code == 403

    new_invite = await client.post(
        "/api/v1/couples/invite",
        json={"couple_name": "Aarav & Kabir"},
        headers=_auth_headers(aarav["access_token"]),
    )
    assert new_invite.status_code == 201
    new_join = await client.post(
        "/api/v1/couples/join",
        json={"invite_code": new_invite.json()["invite_code"]},
        headers=_auth_headers(kabir["access_token"]),
    )
    assert new_join.status_code == 200
    assert new_join.json()["status"] == "ACTIVE"
