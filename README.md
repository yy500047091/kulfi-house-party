# Kulfi House Party

A learning project for a couple-hosted multiplayer party game. The backend supports account pairing, room creation, guest joining, a Redis-backed WebSocket game loop, reconnect recovery, and AI question deck generation with cache and offline fallback.

> **Project status:** Milestones 1–4 have working project implementations. The frontend provides the host dashboard, pairing and room setup, AI deck controls, a QR-based co-host deck, and a guest controller. This is a learning prototype: host account sessions currently use email-only sign-in, payment is not connected, and production deployment hardening is still required. See [the learning guide](LEARNING_GUIDE.md) for a guided tour and next steps.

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

```mermaid
flowchart TD
    Request[Traits + answers + round count] --> Hash[Canonical prompt hash]
    Hash --> Redis{Redis deck cache?}
    Redis -->|Hit| Cached[Return cached deck]
    Redis -->|Miss| Postgres{PostgreSQL deck cache?}
    Postgres -->|Hit| Warm[Warm Redis, return deck]
    Postgres -->|Miss| Provider[Gemini or OpenAI structured output]
    Provider --> Valid{Pydantic validation}
    Valid -->|Provider missing or failed| Fallback[Deterministic offline generator]
    Valid -->|Valid| Save[Save deck in PostgreSQL and Redis]
    Fallback --> Save
    Save --> Attach[Optional room attach and history recording]
```

## Stack

- Python 3.11+, FastAPI, async SQLAlchemy, Pydantic v2, Alembic
- PostgreSQL 16 and Redis 7
- Async WebSockets and Redis Pub/Sub
- Optional Gemini or OpenAI generation; deterministic offline fallback
- Next.js App Router, TypeScript, responsive CSS, `qrcode.react`, native reconnecting WebSocket client
- Docker Compose for local services
- `pytest` and `pytest-asyncio` tests in `backend/tests`

## Product wedge: Couple Lore

The product is designed to sit between a room-code party game and a two-person couples app. Jackbox highlights joining party games from phones with a room code; Kahoot centers on a host running live quizzes; Paired focuses on daily couple activities and sharing answers with a partner ([Jackbox](https://www.jackboxgames.com/presskit/), [Kahoot](https://support.kahoot.com/hc/en-us/articles/360001515188-How-to-host-live-kahoots-with-the-mobile-app), [Paired](https://www.paired.com/frequently-asked-questions)). This project combines the group room with a couple’s own context: both partners co-host, friends play without accounts, and an opt-in “Couple Lore” pack turns shared topics and stories into questions.

The pack has a host-review step before it enters a room. The hosts can inspect generated options, expected answers, and explanations, then attach the deck to a room that is still in the lobby. Previously served themes are excluded from later packs. That makes the intended experience feel personal and repeatable instead of another generic live quiz. The specific category positioning is a product strategy, not a claim that no competitor could offer similar features.

Only submit inside jokes or past answers that both partners agree are suitable for the group. The raw notes are sent in the deck-generation request; the resulting questions are saved with the deck for preview and play.

## Run locally with Docker

Requirements: Docker Desktop with Compose enabled.

```powershell
docker compose up --build
```

The API is at <http://localhost:8000>, interactive API docs at <http://localhost:8000/docs>, PostgreSQL at port `5432`, Redis at `6379`, and the web app at <http://localhost:3000>. Compose applies the Alembic migrations when the API starts. The checked-in `.env.example` contains development-only values; replace credentials and `SECRET_KEY` before exposing a deployment to a network. LLM keys are optional. `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_WS_URL` are embedded into the web build, so set them before `docker compose build web` for a non-local deployment.

Stop services with `Ctrl+C`, then run:

```powershell
docker compose down
```

To run or build the web app outside Docker:

```powershell
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000>. For a production compile use `npm run build` followed by `npm start` (the start script serves Next.js standalone output).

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

## Cloud deployment (container based)

The repository does not provision cloud accounts or managed services. Use any container host that supports separate API and web services, a managed PostgreSQL 16 database, and a Redis service with Pub/Sub enabled. Keep deployment environment files and credentials outside Git.

1. Provision PostgreSQL and Redis. Record their private connection URLs. PostgreSQL must be reachable by the API container and allow the API role to run migrations. Redis must support normal key operations and Pub/Sub; configure TLS and authentication when the provider offers them.
2. Build and push the API image from the repository root:

   ```sh
   docker build -t YOUR_REGISTRY/kulfi-api:latest ./backend
   docker push YOUR_REGISTRY/kulfi-api:latest
   ```

   Configure the API service with `APP_ENV=production`, `DEBUG=false`, a freshly generated `SECRET_KEY`, `DATABASE_URL=postgresql+asyncpg://...`, `REDIS_URL=rediss://...` (or the TLS URL format supplied by your Redis provider), `CORS_ORIGINS=https://YOUR_WEB_HOST`, and the optional LLM provider/key/model variables. Set the container port to `8000`, health check path to `/api/v1/health/ready`, and start command to `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
3. Run database migrations once for each release, before routing traffic to the new API image. Use the same image and environment as the API service, with this one-off command:

   ```sh
   docker run --rm --env-file .env.deploy YOUR_REGISTRY/kulfi-api:latest alembic upgrade head
   ```

   Create `.env.deploy` locally or in your deployment secret manager with the production `DATABASE_URL` and required settings. Never commit that file. Run migrations as a controlled release step rather than starting them independently in every API replica.
4. Build and push the web image with the public API and secure WebSocket URLs embedded at build time:

   ```sh
   docker build -t YOUR_REGISTRY/kulfi-web:latest \
     --build-arg NEXT_PUBLIC_API_URL=https://YOUR_API_HOST \
     --build-arg NEXT_PUBLIC_WS_URL=wss://YOUR_API_HOST \
     ./frontend
   docker push YOUR_REGISTRY/kulfi-web:latest
   ```

   Configure the web service to listen on port `3000`. The `NEXT_PUBLIC_*` variables are build arguments because Next.js embeds them in the browser bundle; changing them only at container runtime will not change an already-built image.
5. Put TLS in front of both services, allow the web origin in the API CORS list, and permit WebSocket upgrades through the API proxy. Set the client URLs to the public API host and `wss://` endpoint. Open the web service, create a host account, pair two accounts, create a room, join from a second browser, and check that a guest reconnect receives a current snapshot.

Before public use, replace email-only host sign-in with a verified identity flow and add rate limiting. Payment and host-pass entitlements are only UI previews. Do not publish API keys or production credentials.

## Learning path

Start with [LEARNING_GUIDE.md](LEARNING_GUIDE.md). It maps the code into small topics, gives you a first-pass explanation of the milestone 2 design, and sets up a staged plan from Python and async basics through machine-coding practice.
