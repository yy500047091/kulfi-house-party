# Week 1: Python fundamentals through Kulfi House Party

This week is a guided code-reading and practice plan. We will use the actual backend rather than learn syntax as disconnected definitions. The goal is to explain what a line does, predict its result, and then write a small version yourself. We will not try to memorize the repository in one sitting.

## The learning loop

For each lesson, follow this order:

1. Read the selected function once without trying to understand every symbol.
2. Mark its inputs, local values, external calls, return value, and possible errors.
3. Explain the syntax in plain English.
4. Predict a normal case and an edge case before looking at the result.
5. Do the exercise without copying the implementation.
6. Explain the code aloud as if you were in an interview.

Track each topic as **explained**, **practiced**, and **explained independently**. A topic is not mastered just because it looks familiar.

## Progress tracker

| Topic group | Explained | Practiced | Can explain independently |
|---|:---:|:---:|:---:|
| Values, types, strings | [ ] | [ ] | [ ] |
| Lists, dictionaries, sets, tuples | [ ] | [ ] | [ ] |
| Conditions and loops | [ ] | [ ] | [ ] |
| Functions, parameters, returns | [ ] | [ ] | [ ] |
| Exceptions and `raise` | [ ] | [ ] | [ ] |
| Classes, modules, imports | [ ] | [ ] | [ ] |
| Type hints and comprehensions | [ ] | [ ] | [ ] |
| Context managers and JSON | [ ] | [ ] | [ ] |
| `async`, `await`, coroutines | [ ] | [ ] | [ ] |
| Pytest assertions and fixtures | [ ] | [ ] | [ ] |

## Topic-to-project map

| Python topic | Where it appears | What to look for |
|---|---|---|
| Variables, values, types, strings | `game_engine.py`: `_parse_iso`, `join_guest` | `ts`, `now_iso`, `str`, `int`, `None`, `.strip()`, `.upper()`, f-strings |
| Lists, dictionaries, sets, tuples | `game_engine.py`: `_sorted_leaderboard`, `_is_idempotent_duplicate`; `ai_deck_service.py`: `_generate_deterministic_fallback` | Ordered collections, key/value lookups, unique values, fixed sequences |
| `if`, `for`, `while`, `break`, `continue` | `game_engine.py`: `execute_host_command`; `ws.py`: `room_websocket_gateway`; `test_realtime_engine.py`: `ws_server_url`, `_recv_until` | Branching, iterating, waiting, skipping invalid items, ending a retry loop |
| Functions, parameters, return values | `game_engine.py`: `submit_player_answer`; `redis_manager.py`: `cas_update_room_state` | How values enter a function and what comes back |
| Exceptions and `raise` | `couple_service.py`; `game_engine.py`: state transition checks; `schemas/game.py`: `clean_nickname` | How invalid actions stop normal flow and become API errors |
| Classes, imports, modules | `GameEngine`, `RedisManager`, `RoomPhase` | Grouping behavior, reusing code, and names imported from other files |
| Type hints | `schemas/game.py`, service signatures | What a function expects and promises; hints are not a replacement for runtime validation |
| Comprehensions | `game_engine.py`: `_sorted_leaderboard`, event payload construction; `redis_manager.py`: `save_players_bulk` | Building a list or dictionary from another collection in one expression |
| Context managers | `redis_manager.py`: `async with client.pipeline(...)`; `ws.py`: `async with redis.subscribe_room(...)`; `conftest.py` | Reliable setup and cleanup around resources |
| JSON | `redis_manager.py`: `orjson.dumps` / `orjson.loads`; `ws.py`: incoming WebSocket frames | Converting Python values to bytes/text and back |
| `async`, `await`, coroutines | `ws.py`: `room_websocket_gateway`; Redis methods | Pausing while network I/O waits without blocking the worker thread |
| Pytest assertions and fixtures | `tests/conftest.py`, `test_realtime_engine.py` | Reusable setup, test inputs, and assertions about observable behavior |

## Seven-day plan

### Day 1 — Values, variables, and collections

Study names and assignment, `str`, `int`, `bool`, `None`, f-strings, list indexing, dictionary keys/values, tuple immutability, and sets. Start with the starter deck and `_sorted_leaderboard` in `game_engine.py`. Then inspect the set of allowed phases in `_is_idempotent_duplicate` and the tuple of round types in the AI fallback.

Practice: create a dictionary for three players, add their scores, sort them, and return the top two names. Explain why a dictionary is useful for looking up one player's score and why the result is a list.

### Day 2 — Conditions and loops

Study comparisons, truthiness, `if`/`elif`/`else`, `for`, `while`, `break`, and `continue`. Read `execute_host_command` to see phase checks. Read `room_websocket_gateway` to see the receive loop and message branches. In `test_realtime_engine.py`, `_recv_until` keeps reading until the expected event arrives; the server-start fixture retries until a socket opens, then breaks.

Practice: loop through answer records, skip a missing or invalid record with `continue`, and count valid answers. Add a maximum-tries condition so a loop cannot continue forever.

### Day 3 — Functions, parameters, returns, and errors

Study positional and keyword arguments, defaults, return values, local variables, exceptions, and `raise`. Trace `submit_player_answer` from inputs to its success response. Then follow an expired answer and a duplicate answer. Read `couple_service.py` to see how domain exceptions carry an HTTP status and message.

Practice: write a function that accepts a round deadline and a server time, returns whether an answer is still allowed, and raises `ValueError` for malformed input. Add tests for before, exactly at, and after the deadline.

### Day 4 — Classes, modules, and type hints

Study imports, module paths, classes, methods, `self`, `@staticmethod`, and annotations. Read the `GameEngine` class and `RedisManager`. Trace `ParticipantRole`, `RoomPhase`, and `StateSnapshotPayload` in `schemas/game.py` into the WebSocket route.

Remember: a type hint such as `room_code: str` documents the intended value and helps tools catch mistakes. Pydantic performs runtime validation for schema instances; a regular Python annotation does not automatically validate input.

Practice: define a small `Player` dataclass or class, annotate its score, and write a function that converts it to the dictionary shape used by the leaderboard. Compare your shape with `LeaderboardEntry`.

### Day 5 — Comprehensions and resource cleanup

Study list, set, and dictionary comprehensions, then compare them to ordinary loops. Read `_sorted_leaderboard` and `save_players_bulk`. Next read `async with` in `RedisManager` and `async with` / `async for` in the WebSocket route. A context manager makes cleanup happen even if an exception interrupts the block.

Practice: rewrite a comprehension as a `for` loop, then rewrite the loop back. For each version, explain the input collection, the output collection, and any filter condition.

### Day 6 — JSON and asynchronous code

Study JSON objects/arrays, serialization, deserialization, `async def`, `await`, coroutine objects, and asynchronous iterators. Trace one guest message: WebSocket text → `orjson.loads` → Pydantic payload → game service → Redis → response frame.

Key rule: calling an `async def` function produces a coroutine; `await` runs it until its asynchronous work completes. Do not add `await` to ordinary synchronous work such as reading a local dictionary.

Practice: write a tiny async function that awaits a fake network operation, then explain what the event loop can do while that operation waits. Identify three awaited calls in `submit_player_answer` and the I/O each one performs.

### Day 7 — Pytest, fixtures, and a small machine-coding round

Study `assert`, test naming, fixtures, setup/teardown with `yield`, and `pytest.raises`. Read `conftest.py` before `test_realtime_engine.py`: fixtures provide the isolated database, Redis manager, and API client. Read one assertion at a time and ask what externally visible behavior it proves.

Timed kata (45 minutes): implement a pure function that accepts answer records and a deadline, rejects late submissions, and returns a leaderboard. Write tests for a correct answer, a late answer, duplicate player IDs, empty input, and deterministic tie ordering. State time and space complexity before coding.

## Syntax notebook

Use this as a checklist, not as a substitute for reading the source:

```python
name: str = "Rohan"                    # annotation plus assignment
score: int = 0
players: list[str] = ["Rohan"]          # ordered, mutable collection
scores: dict[str, int] = {name: score}  # key -> value lookup
roles: set[str] = {"HOST_A", "GUEST"}    # unique values
pair: tuple[str, str] = ("A", "B")       # fixed ordered pair

if score == 0:
    print(f"{name} has not scored yet")

for player in players:
    if not player.strip():
        continue
    print(player)

def add_points(current: int, points: int = 0) -> int:
    return current + points

try:
    points = int("10")
except ValueError as exc:
    raise ValueError("Points must be a number") from exc
```

In the real project, follow the same ideas in `game_engine.py`, `schemas/game.py`, and `redis_manager.py`; then compare this small example with the production flow and its failure cases.

## Mastery checks

At the end of Week 1, you should be able to:

- Explain each topic above using one real code location from this project.
- Trace a guest answer from JSON frame to Redis response without skipping a boundary.
- Write a small typed function, explain its error behavior, and test normal and edge cases.
- Explain why the WebSocket route is async and why a dictionary lookup is not.
- Read a pytest fixture and describe what happens before the test, during `yield`, and during cleanup.

Keep a separate record for **explained**, **practiced**, and **explained independently** for each row. We will revisit weak spots rather than rush into harder topics.
