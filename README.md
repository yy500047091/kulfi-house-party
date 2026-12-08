# Kulfi House Party

A learning project for a couple-hosted multiplayer party game. The backend supports account pairing, room creation, guest joining, a Redis-backed WebSocket game loop, reconnect recovery, and AI question deck generation with cache and offline fallback.

> **Project status:** Milestones 1 and 2 are implemented in the backend. AI deck generation (Milestone 3) is also present in the backend. The Next.js frontend (Milestone 4) is **not implemented yet**: `frontend/Dockerfile` currently starts a small placeholder HTTP response. See [the learning guide](LEARNING_GUIDE.md) for a guided tour and next steps.

## Architecture

```mermaid
flowchart LR
    Browser[Host and guest clients] -->|REST: accounts, pairing, rooms, decks| API[FastAPI]
    Browser <-->|WebSocket: commands, answers, events| WS[WebSocket gateway]
    API --> PG[(PostgreSQL)]
    API --> Redis[(Redis: room state, answers, Pub/Sub, cache)]
    WS --> Redis
    API --> AI[Gemini or OpenAI]
    AI -->|validated structured deck| API
    API -->|offline deterministic fallback| API
```

### WebSocket room state machine

```mermaid
stateDiagram-v2
    [*] --> LOBBY
    LOBBY --> QUESTION: host START_GAME
    QUESTION --> LOCKED: host LOCK_QUESTION
    QUESTION --> REVEAL: host REVEAL_ANSWER / deadline flow
    LOCKED --> REVEAL: host REVEAL_ANSWER
    REVEAL --> LEADERBOARD: host SHOW_LEADERBOARD
    LEADERBOARD --> QUESTION: host NEXT_QUESTION
    LEADERBOARD --> ENDED: final round
    ENDED --> [*]
```

Room state lives in Redis with a TTL; application workers do not own authoritative room state in Python memory. A reconnecting client is identified using its persisted reconnect token and receives a `STATE_SNAPSHOT`, including the current phase, server time, remaining time, scores, and (for a guest) whether their answer was accepted. Correct answers are only included during reveal phases. Redis Pub/Sub carries room broadcasts. Host state changes use a Redis Lua compare-and-swap on `state_version`, so one concurrent host action wins and a matching stale action can receive an idempotent acknowledgement.

### AI deck cache and deduplication

The backend hashes normalized generation inputs, checks Redis first, then PostgreSQL, and only then calls the configured model. Model output is validated against Pydantic schemas. When no key is configured or generation fails, a deterministic offline generator is used. Served question hashes and theme tags are recorded in PostgreSQL and excluded from later generation prompts.

## Stack

- Python 3.11+, FastAPI, async SQLAlchemy, Pydantic v2, Alembic
- PostgreSQL 16 and Redis 7
- Async WebSockets and Redis Pub/Sub
- Optional Gemini or OpenAI generation; deterministic offline fallback
- Docker Compose for local services
- `pytest` and `pytest-asyncio` tests in `backend/tests`

## Run locally with Docker

Requirements: Docker Desktop with Compose enabled.

```powershell
docker compose up --build
```

The API is at <http://localhost:8000>, interactive API docs at <http://localhost:8000/docs>, PostgreSQL at port `5432`, Redis at `6379`, and the current frontend placeholder at <http://localhost:3000>. Compose applies the Alembic migrations when the API starts. The checked-in `.env.example` contains development-only values; replace credentials and `SECRET_KEY` before exposing a deployment to a network. LLM keys are optional.

Stop services with `Ctrl+C`, then run:

```powershell
docker compose down
```

Add `-v` only when you intentionally want to delete the local PostgreSQL and Redis volumes.

## Run backend tests

With Docker services available, from the repository root:

```powershell
docker compose up -d postgres redis
docker compose run --build --rm api pytest -q
```

The tests use isolated database and Redis fixtures; inspect `backend/tests/conftest.py` for the exact setup. To run without Docker, install `backend` with its `dev` extra and provide test PostgreSQL/Redis URLs expected by the fixtures.

## API map

- `POST /api/v1/users` — create a host account
- `POST /api/v1/couples/invite`, `POST /api/v1/couples/join` — pair two accounts
- `POST /api/v1/couples/unpair` — archive pairing history and free both accounts
- `POST /api/v1/rooms` — create a room as an active couple
- `POST /api/v1/rooms/{room_code}/join` — join as an account-free guest
- `WS /api/v1/ws/rooms/{room_code}` — room events, host commands and player answers
- `POST /api/v1/decks/generate` — generate or load a couple's party deck (see API docs for auth/schema)

## Deployment

The Compose file is for local development, not a cloud production deployment. A real deployment needs managed PostgreSQL and Redis, TLS, production secrets, allowed-origin configuration, migrations as a release step, and separate API/web builds. The web application and deployment workflow remain future work. Do not publish API keys or production credentials.

## Learning path

Start with [LEARNING_GUIDE.md](LEARNING_GUIDE.md). It maps the code into small topics, gives you a first-pass explanation of the milestone 2 design, and sets up a staged plan from Python and async basics through machine-coding practice.
