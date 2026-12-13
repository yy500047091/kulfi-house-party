# Learning guide: own the project, then build interview skill

This is a study map, not a claim that one read-through makes every line mastered. We will work through the real source in small lessons: explain a file, trace a request, predict behavior, then make a small change and reason about it. The goal is that you can explain decisions and trade-offs without memorizing code.

For a day-by-day plan covering the Week 1 Python fundamentals you listed, use [WEEK_1_PYTHON_FUNDAMENTALS.md](WEEK_1_PYTHON_FUNDAMENTALS.md).

## First, what is actually built?

The project has backend foundations for users, six-character couple invites, unpair/archive, room creation, Redis state, WebSocket gameplay, and reliability tests. It also has an AI deck service with structured schemas, caching, history-based deduplication, and fallback generation. The Next.js frontend now includes host account/pairing setup, room and deck controls, a QR co-host screen, and a guest controller. Email-only host sign-in and non-functional payment toggles are prototype limitations, not production-ready authentication or monetization.

The central Milestone 2 idea is **Redis is authoritative**. A WebSocket connection is temporary; a room survives a disconnect because its state is stored outside that connection and outside the Python worker. On reconnect, the server uses a reconnect token to identify the player, loads room state, and sends one snapshot. Host commands include a state version; a Redis Lua script checks the expected version and writes the next state atomically. This closes the “both hosts clicked Next” race.

## Vocabulary you should be able to explain

| Term | Meaning in this project |
|---|---|
| API / endpoint | A named HTTP operation, such as `POST /api/v1/rooms`. |
| Request / response schema | Pydantic models validate incoming JSON and shape outgoing data. |
| Async / `await` | Lets a worker pause while network or database I/O is pending, then resume without blocking the thread. |
| WebSocket | A long-lived two-way connection used for live game events. |
| Redis key / TTL | A named stored value; time-to-live lets temporary room data expire automatically. |
| Pub/Sub | Redis broadcasts an event to workers subscribed to a room channel; it is not durable message history. |
| State machine | A set of allowed phases and transitions (`LOBBY` → `QUESTION` → `REVEAL`, etc.). |
| Race condition | The result depends on timing of concurrent operations. |
| Compare-and-swap (CAS) | Apply an update only if a stored version still equals the version you read. |
| Idempotent acknowledgement | A retry can safely report that the intended transition already happened. |
| Snapshot hydration | Rebuild the client's current view from authoritative persisted state after reconnect. |
| UTC deadline | The server compares an answer against the stored round end time; client timers are display-only. |
| JWT / reconnect token | JWT proves an account session; reconnect token restores a participant's room session. |
| SQLAlchemy / Alembic | Python database mapping/query toolkit / database migration tool. |
| Cache / prompt hash | Reuse output for identical inputs; hash gives a stable lookup key without storing the full prompt as the key. |
| Structured output | Model-generated data is parsed and checked against a schema before the app uses it. |

## Milestone 2 source map

Read in this order. For each file, first identify its inputs, outputs, external I/O, and errors. Then trace one real flow through it.

1. `backend/app/schemas/game.py` — message and state data shapes; enums and Pydantic validation.
2. `backend/app/services/redis_manager.py` — key naming, serialization, TTL, Pub/Sub, Lua CAS.
3. `backend/app/services/game_engine.py` — game rules, phase changes, snapshots, answer checks and scoring.
4. `backend/app/api/routes/ws.py` — accepts connections, authorizes scopes, routes frames, handles heartbeat and cleanup.
5. `backend/app/api/routes/rooms.py` — REST room creation, host session, guest preview and join.
6. `backend/tests/test_realtime_engine.py` — executable examples of races, reconnect, deadline and permissions.
7. `backend/app/main.py` and `backend/app/api/deps.py` — application startup/shutdown and injected database/Redis dependencies.

For the completed web milestone, trace these files after the backend flows:

- `frontend/src/app/page.tsx` — host registration/session, pairing, room creation, and the reviewed Couple Lore generation/attach flow.
- `frontend/src/app/host/[room_code]/page.tsx` — co-host session, QR link, room controls, and leaderboard.
- `frontend/src/app/join/[room_code]/page.tsx` — account-free guest join, answer UI, and reconnect restore.
- `frontend/src/lib/api.ts` — REST and WebSocket URL construction plus API error handling.
- `frontend/src/lib/use-room-socket.ts` — message handling, heartbeat replies, room snapshot state, and retry backoff.
- `frontend/src/lib/use-browser-storage.ts` and `use-now.ts` — persistent browser tokens and a server-time-aligned countdown.
- `frontend/src/components/shell.tsx` and `frontend/src/app/globals.css` — shared layout and responsive theme styling.

### Trace these three flows

**Connect and recover:** `ws.py` → `GameEngine.resolve_ws_participant` → `GameEngine.build_state_snapshot` → Redis reads → `STATE_SNAPSHOT`.

**Two hosts advance once:** host WebSocket frame → Pydantic command validation → `execute_host_command` → next version → `cas_update_room_state` Lua script → Pub/Sub broadcast / idempotent acknowledgement.

**Guest answers safely:** `player_submit` scope → guest-only authorization → `submit_player_answer` → server UTC deadline and duplicate checks → Redis answer storage → reveal-time scoring.

## How we will study each lesson

For each small section of code, use this loop:

1. Define unfamiliar syntax in plain English (`async def`, type annotation, decorator, context manager, etc.).
2. Trace values from caller to return value, including failures.
3. Explain why the code uses this data structure or boundary.
4. Predict the result for a normal case and an edge case before running anything.
5. Make a small exercise change, review the diff, and explain the behavior back in your own words.

Do not try to memorize every line at once. Learn syntax in context and revisit it through tracing and implementation.

## Suggested progression

### Stage 1 — Python and reading code

Functions, arguments, return values, exceptions, dictionaries/lists/sets, classes, imports, type annotations, `async`/`await`, context managers, JSON, and pytest assertions. Practice by explaining a helper from top to bottom and writing a tiny pure-Python version without FastAPI or Redis.

### Stage 2 — Backend foundations

HTTP verbs/status codes, FastAPI routing and dependency injection, Pydantic validation, JWT basics, SQL tables/transactions/migrations, Redis data types/TTL, and Docker networking. Trace user registration and invite pairing before gameplay.

### Stage 3 — Realtime and reliability

WebSocket lifecycle, Pub/Sub limits, state machines, concurrent tasks, heartbeat, reconnection, authoritative clocks, CAS, idempotency, and failure cleanup. Reproduce the test scenarios mentally, then implement a small in-memory CAS kata before changing the Redis version.

### Stage 4 — AI service and product frontend

Structured generation, prompt inputs/hashing, cache tiers, fallback behavior, schema validation, then TypeScript/React/Next.js, QR flow, browser storage, reconnect backoff and accessible responsive UI. These parts are implemented; study them after backend flows and improve them through small feature exercises.

### Stage 5 — Interview readiness for 2+ year roles

Practice explaining a feature end-to-end, discussing alternatives and trade-offs, reading/debugging unfamiliar code, and machine-coding a small API or realtime feature under a time limit. Pair project work with data structures: arrays/strings, hash maps/sets, stacks/queues, sorting/search, trees/graphs basics, and complexity analysis. We will calibrate depth honestly to your one year of non-IT experience and close gaps with concrete practice, not inflate the experience claim.

## Starter questions for the first lesson

Before we change code, try to answer these in your own words:

1. Why does `await redis.get_room_state(...)` need `await`, while a normal dictionary lookup does not?
2. What bad outcome can happen if both hosts read `state_version == 3` and each writes version 4 without an atomic check?
3. Why must the server validate `round_end_timestamp` even though the guest has a countdown bar?
4. What information does a reconnect token restore that a WebSocket connection itself cannot preserve?
5. Which test would you read first to understand reconnection, and what assertions prove that recovery worked?

Answer these and we can begin with a line-by-line walkthrough of `game.py` schemas, then follow one command through the gateway and engine.
