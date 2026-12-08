from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import orjson
from redis.asyncio import ConnectionPool, Redis
from redis.asyncio.client import PubSub
from redis.commands.core import AsyncScript

from app.core.config import get_settings

# Atomic Compare-And-Swap on Redis room state_version.
# Prevents dual-host race conditions when Partner A & Partner B tap a control simultaneously.
_CAS_ROOM_STATE_LUA = """
local raw = redis.call('GET', KEYS[1])
if not raw then
    return {0, -1, ''}
end
local current = cjson.decode(raw)
local expected_version = tonumber(ARGV[1])
if tonumber(current['state_version']) ~= expected_version then
    return {0, tonumber(current['state_version']), raw}
end
local ttl = tonumber(ARGV[3])
redis.call('SET', KEYS[1], ARGV[2], 'EX', ttl)
local next_state = cjson.decode(ARGV[2])
return {1, tonumber(next_state['state_version']), ARGV[2]}
"""


class RedisManager:
    """Async Redis manager for zero-in-memory room state, Lua CAS locking, and Pub/Sub."""

    def __init__(self, redis_url: str | None = None, default_ttl_seconds: int | None = None) -> None:
        settings = get_settings()
        self._redis_url = redis_url or settings.redis_url
        self._default_ttl = default_ttl_seconds or settings.room_state_ttl_seconds
        self._pool: ConnectionPool | None = None
        self._client: Redis | None = None
        self._cas_script: AsyncScript | None = None

    async def connect(self) -> None:
        """Initialize the shared async Redis connection pool and register Lua scripts."""
        if self._client is not None:
            return
        self._pool = ConnectionPool.from_url(
            self._redis_url,
            max_connections=50,
            decode_responses=False,
        )
        self._client = Redis(connection_pool=self._pool)
        await self._client.ping()
        self._cas_script = self._client.register_script(_CAS_ROOM_STATE_LUA)

    async def close(self) -> None:
        """Close active Redis client and release pool sockets cleanly."""
        self._cas_script = None
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        if self._pool is not None:
            await self._pool.disconnect()
            self._pool = None

    @property
    def client(self) -> Redis:
        """Return initialized Redis client or raise if lifespan startup did not run."""
        if self._client is None:
            raise RuntimeError("RedisManager is not connected. Call connect() during startup.")
        return self._client

    async def ping(self) -> bool:
        """Verify Redis responsiveness for readiness health checks."""
        return bool(await self.client.ping())

    # ------------------------------------------------------------------
    # Deterministic Key Namespacing
    # ------------------------------------------------------------------
    @staticmethod
    def room_state_key(room_code: str) -> str:
        return f"kulfi:room:{room_code.upper()}:state"

    @staticmethod
    def room_players_key(room_code: str) -> str:
        return f"kulfi:room:{room_code.upper()}:players"

    @staticmethod
    def room_reconnect_key(room_code: str) -> str:
        return f"kulfi:room:{room_code.upper()}:reconnect"

    @staticmethod
    def room_answers_key(room_code: str, round_index: int) -> str:
        return f"kulfi:room:{room_code.upper()}:answers:{round_index}"

    @staticmethod
    def room_pubsub_channel(room_code: str) -> str:
        return f"kulfi:room:{room_code.upper()}:events"

    @staticmethod
    def deck_cache_key(couple_id: str, prompt_hash: str) -> str:
        return f"kulfi:deck:{couple_id}:{prompt_hash}"

    # ------------------------------------------------------------------
    # Room State & Atomic Lua CAS Operations (Zero In-Memory State)
    # ------------------------------------------------------------------
    async def create_room_state_if_absent(
        self,
        room_code: str,
        state: dict[str, Any],
        ttl_seconds: int | None = None,
    ) -> bool:
        """Atomically reserve a room code in Redis using SET NX EX to prevent collisions."""
        ttl = ttl_seconds or self._default_ttl
        payload = orjson.dumps(state)
        created = await self.client.set(
            self.room_state_key(room_code),
            payload,
            nx=True,
            ex=ttl,
        )
        return bool(created)

    async def get_room_state(self, room_code: str) -> dict[str, Any] | None:
        """Fetch serialized room state JSON from Redis."""
        raw = await self.client.get(self.room_state_key(room_code))
        if raw is None:
            return None
        return orjson.loads(raw)

    async def set_room_state(
        self,
        room_code: str,
        state: dict[str, Any],
        ttl_seconds: int | None = None,
    ) -> None:
        """Persist updated room state in Redis and refresh its TTL."""
        ttl = ttl_seconds or self._default_ttl
        await self.client.set(
            self.room_state_key(room_code),
            orjson.dumps(state),
            ex=ttl,
        )

    async def cas_update_room_state(
        self,
        room_code: str,
        expected_version: int,
        new_state: dict[str, Any],
        ttl_seconds: int | None = None,
    ) -> tuple[bool, int, dict[str, Any] | None]:
        """Atomically update room state only if Redis state_version == expected_version."""
        if self._cas_script is None:
            self._cas_script = self.client.register_script(_CAS_ROOM_STATE_LUA)

        ttl = ttl_seconds or self._default_ttl
        result = await self._cas_script(
            keys=[self.room_state_key(room_code)],
            args=[str(expected_version), orjson.dumps(new_state), str(ttl)],
        )
        applied = bool(int(result[0]))
        current_version = int(result[1])
        raw_state = result[2]
        if not raw_state:
            return False, -1, None
        return applied, current_version, orjson.loads(raw_state)

    async def delete_room(self, room_code: str) -> None:
        """Remove active room keys (used on room teardown or couple unpair)."""
        keys = [
            self.room_state_key(room_code),
            self.room_players_key(room_code),
            self.room_reconnect_key(room_code),
        ]
        async for answer_key in self.client.scan_iter(
            match=f"kulfi:room:{room_code.upper()}:answers:*"
        ):
            keys.append(answer_key.decode() if isinstance(answer_key, bytes) else answer_key)
        if keys:
            await self.client.delete(*keys)

    # ------------------------------------------------------------------
    # Player Registry & Reconnect Token Operations
    # ------------------------------------------------------------------
    async def upsert_player(
        self,
        room_code: str,
        player_id: str,
        player_data: dict[str, Any],
        ttl_seconds: int | None = None,
    ) -> None:
        """Store guest player profile/score and reconnect_token index in Redis."""
        ttl = ttl_seconds or self._default_ttl
        players_key = self.room_players_key(room_code)
        reconnect_key = self.room_reconnect_key(room_code)
        async with self.client.pipeline(transaction=True) as pipe:
            pipe.hset(players_key, player_id, orjson.dumps(player_data))
            pipe.expire(players_key, ttl)
            pipe.hset(reconnect_key, player_data["reconnect_token"], player_id)
            pipe.expire(reconnect_key, ttl)
            await pipe.execute()

    async def get_player(self, room_code: str, player_id: str) -> dict[str, Any] | None:
        raw = await self.client.hget(self.room_players_key(room_code), player_id)
        if raw is None:
            return None
        return orjson.loads(raw)

    async def get_player_by_reconnect_token(
        self,
        room_code: str,
        reconnect_token: str,
    ) -> dict[str, Any] | None:
        raw_pid = await self.client.hget(self.room_reconnect_key(room_code), reconnect_token)
        if raw_pid is None:
            return None
        player_id = raw_pid.decode() if isinstance(raw_pid, bytes) else raw_pid
        return await self.get_player(room_code, player_id)

    async def get_all_players(self, room_code: str) -> dict[str, dict[str, Any]]:
        raw_map = await self.client.hgetall(self.room_players_key(room_code))
        players: dict[str, dict[str, Any]] = {}
        for k, v in raw_map.items():
            pid = k.decode() if isinstance(k, bytes) else k
            players[pid] = orjson.loads(v)
        return players

    async def set_player_connected(
        self,
        room_code: str,
        player_id: str,
        connected: bool,
        last_seen_at: str | None = None,
    ) -> dict[str, Any] | None:
        player = await self.get_player(room_code, player_id)
        if player is None:
            return None
        player["connected"] = connected
        if last_seen_at is not None:
            player["last_seen_at"] = last_seen_at
        await self.client.hset(self.room_players_key(room_code), player_id, orjson.dumps(player))
        return player

    async def save_players_bulk(
        self,
        room_code: str,
        players: dict[str, dict[str, Any]],
        ttl_seconds: int | None = None,
    ) -> None:
        if not players:
            return
        ttl = ttl_seconds or self._default_ttl
        players_key = self.room_players_key(room_code)
        mapping = {pid: orjson.dumps(pdata) for pid, pdata in players.items()}
        async with self.client.pipeline(transaction=True) as pipe:
            pipe.hset(players_key, mapping=mapping)
            pipe.expire(players_key, ttl)
            await pipe.execute()

    async def get_player_count(self, room_code: str) -> int:
        """Return number of registered players for a room."""
        return int(await self.client.hlen(self.room_players_key(room_code)))

    # ------------------------------------------------------------------
    # Isolated Per-Round Player Answer Operations
    # ------------------------------------------------------------------
    async def submit_answer_if_absent(
        self,
        room_code: str,
        round_index: int,
        player_id: str,
        answer_record: dict[str, Any],
        ttl_seconds: int | None = None,
    ) -> bool:
        """Atomically record a player's answer once per round via HSETNX."""
        ttl = ttl_seconds or self._default_ttl
        answers_key = self.room_answers_key(room_code, round_index)
        inserted = bool(
            await self.client.hsetnx(answers_key, player_id, orjson.dumps(answer_record))
        )
        await self.client.expire(answers_key, ttl)
        return inserted

    async def get_player_answer(
        self,
        room_code: str,
        round_index: int,
        player_id: str,
    ) -> dict[str, Any] | None:
        raw = await self.client.hget(self.room_answers_key(room_code, round_index), player_id)
        if raw is None:
            return None
        return orjson.loads(raw)

    async def get_round_answers(self, room_code: str, round_index: int) -> dict[str, dict[str, Any]]:
        raw_map = await self.client.hgetall(self.room_answers_key(room_code, round_index))
        answers: dict[str, dict[str, Any]] = {}
        for k, v in raw_map.items():
            pid = k.decode() if isinstance(k, bytes) else k
            answers[pid] = orjson.loads(v)
        return answers

    # ------------------------------------------------------------------
    # Pub/Sub Fanout Helpers (for Multi-Worker WebSocket Broadcast)
    # ------------------------------------------------------------------
    async def publish_room_event(self, room_code: str, event: dict[str, Any]) -> int:
        """Publish a room broadcast event across all API worker processes."""
        return int(
            await self.client.publish(
                self.room_pubsub_channel(room_code),
                orjson.dumps(event),
            )
        )

    @asynccontextmanager
    async def subscribe_room(self, room_code: str) -> AsyncIterator[PubSub]:
        """Subscribe to a room's Pub/Sub channel and guarantee unsubscription on exit."""
        pubsub = self.client.pubsub()
        channel = self.room_pubsub_channel(room_code)
        await pubsub.subscribe(channel)
        try:
            yield pubsub
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()


redis_manager = RedisManager()
