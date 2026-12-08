from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from app.core.config import get_settings
from app.core.security import generate_reconnect_token, utc_now
from app.schemas.game import (
    GuestJoinRequest,
    GuestJoinResponse,
    HostCommandPayload,
    LeaderboardEntry,
    ParticipantRole,
    PlayerSubmitPayload,
    QuestionItem,
    RoomPhase,
    StateSnapshotPayload,
)
from app.services.couple_service import BadRequestError, ConflictError, NotFoundError
from app.services.redis_manager import RedisManager

DEFAULT_STARTER_DECK: list[dict[str, Any]] = [
    {
        "id": "starter-1",
        "round_type": "trivia",
        "prompt": "Which 90s Bollywood classic features the iconic dialogue 'Bade bade deshon mein aisi chhoti chhoti baatein hoti rehti hain'?",
        "options": [
            "Dilwale Dulhania Le Jayenge",
            "Kuch Kuch Hota Hai",
            "Kabhi Khushi Kabhie Gham",
            "Hum Aapke Hain Koun",
        ],
        "correct_option": 0,
        "explanation": "Raj (Shah Rukh Khan) says this to Simran in DDLJ (1995).",
        "theme_tag": "bollywood_classics",
    },
    {
        "id": "starter-2",
        "round_type": "know_us",
        "prompt": "During a chaotic weekend road trip, what is the co-hosts' non-negotiable pit stop?",
        "options": [
            "Filter coffee or masala chai",
            "Drive-thru fries",
            "Skipping stops to beat GPS ETA",
            "Buying obscure regional snacks",
        ],
        "correct_option": 0,
        "explanation": "No Indian road trip survives without a hot chai or filter coffee stop!",
        "theme_tag": "road_trips",
    },
    {
        "id": "starter-3",
        "round_type": "trivia",
        "prompt": "What dessert literally translates to 'covered' or 'closed' in Persian and is traditionally frozen in clay matkas?",
        "options": [
            "Gulab Jamun",
            "Kulfi",
            "Rasmalai",
            "Gajar Halwa",
        ],
        "correct_option": 1,
        "explanation": "Kulfi comes from the Persian word 'Qulfi' (covered cup) and originated in the Mughal era.",
        "theme_tag": "indian_food",
    },
    {
        "id": "starter-4",
        "round_type": "more_likely",
        "prompt": "Who among the guests is most likely to turn a casual 9 PM chai hangout into a 2 AM antakshari marathon?",
        "options": [
            "The friend holding the aux cord",
            "The quiet one who suddenly knows every Kishore Kumar lyric",
            "Both co-hosts together",
            "The friend who already ordered midnight biryani",
        ],
        "correct_option": None,
        "explanation": "Crowd-consensus round! Points go to voters matching the room's top pick.",
        "theme_tag": "house_party_vibes",
    },
    {
        "id": "starter-5",
        "round_type": "trivia",
        "prompt": "In competitive house-party board games, which move almost always triggers a dramatic couple alliance?",
        "options": [
            "Trading the last +4 Wild card in UNO",
            "Passing on Park Place in Monopoly",
            "Playing a 2-letter word in Scrabble",
            "Folding pre-flop in Teen Patti",
        ],
        "correct_option": 0,
        "explanation": "Nothing tests a relationship quite like a stacked +4 in UNO.",
        "theme_tag": "game_night",
    },
]


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    return datetime.fromisoformat(ts)


def _compute_remaining_ms(phase: str, round_end_iso: str | None, now: datetime) -> int:
    if phase != RoomPhase.QUESTION.value or not round_end_iso:
        return 0
    end_dt = _parse_iso(round_end_iso)
    if end_dt is None:
        return 0
    return max(0, int((end_dt - now).total_seconds() * 1000))


def _sorted_leaderboard(players: dict[str, dict[str, Any]]) -> list[LeaderboardEntry]:
    entries = [
        LeaderboardEntry(
            player_id=pdata["player_id"],
            nickname=pdata["nickname"],
            avatar_emoji=pdata.get("avatar_emoji", "🥭"),
            score=int(pdata.get("score", 0)),
            connected=bool(pdata.get("connected", False)),
        )
        for pdata in players.values()
    ]
    entries.sort(key=lambda item: (-item.score, item.nickname.lower()))
    return entries


class GameEngine:
    """Stateless game engine operating strictly over Redis room state & Pub/Sub."""

    @staticmethod
    async def join_guest(
        redis: RedisManager,
        room_code: str,
        payload: GuestJoinRequest,
    ) -> GuestJoinResponse:
        normalized_code = room_code.strip().upper()
        state = await redis.get_room_state(normalized_code)
        if state is None:
            raise NotFoundError(f"Room '{normalized_code}' does not exist or has expired.")
        if state.get("phase") == RoomPhase.ENDED.value:
            raise BadRequestError("This party room has already ended.")

        now_iso = utc_now().isoformat()

        # Seamless guest session restoration when browser submits persisted reconnect_token
        if payload.reconnect_token:
            existing = await redis.get_player_by_reconnect_token(
                normalized_code, payload.reconnect_token
            )
            if existing is not None:
                existing["nickname"] = payload.nickname
                existing["avatar_emoji"] = payload.avatar_emoji
                existing["connected"] = True
                existing["last_seen_at"] = now_iso
                await redis.upsert_player(normalized_code, existing["player_id"], existing)
                players = await redis.get_all_players(normalized_code)
                await redis.publish_room_event(
                    normalized_code,
                    {
                        "scope": "room_broadcast",
                        "type": "PLAYER_LIST_UPDATED",
                        "scores": [e.model_dump() for e in _sorted_leaderboard(players)],
                        "server_now": now_iso,
                    },
                )
                return GuestJoinResponse(
                    room_code=normalized_code,
                    player_id=existing["player_id"],
                    nickname=existing["nickname"],
                    avatar_emoji=existing["avatar_emoji"],
                    reconnect_token=existing["reconnect_token"],
                    score=int(existing.get("score", 0)),
                    theme=state.get("theme", "midnight_neon"),
                )

        player_id = str(uuid4())
        reconnect_token = generate_reconnect_token()
        player_record = {
            "player_id": player_id,
            "nickname": payload.nickname,
            "avatar_emoji": payload.avatar_emoji,
            "reconnect_token": reconnect_token,
            "score": 0,
            "connected": True,
            "joined_at": now_iso,
            "last_seen_at": now_iso,
        }
        await redis.upsert_player(normalized_code, player_id, player_record)
        players = await redis.get_all_players(normalized_code)
        await redis.publish_room_event(
            normalized_code,
            {
                "scope": "room_broadcast",
                "type": "PLAYER_LIST_UPDATED",
                "scores": [e.model_dump() for e in _sorted_leaderboard(players)],
                "server_now": now_iso,
            },
        )
        return GuestJoinResponse(
            room_code=normalized_code,
            player_id=player_id,
            nickname=payload.nickname,
            avatar_emoji=payload.avatar_emoji,
            reconnect_token=reconnect_token,
            score=0,
            theme=state.get("theme", "midnight_neon"),
        )

    @staticmethod
    async def resolve_ws_participant(
        redis: RedisManager,
        room_code: str,
        reconnect_token: str | None,
        jwt_user_id: str | None,
    ) -> tuple[ParticipantRole, str, str] | None:
        """Identify WebSocket caller as HOST_A, HOST_B, or GUEST strictly from Redis state."""
        state = await redis.get_room_state(room_code)
        if state is None:
            return None

        host_tokens: dict[str, str] = state.get("host_reconnect_tokens", {})
        partner_a_id = str(state.get("partner_a_id", ""))
        partner_b_id = str(state.get("partner_b_id", ""))

        if reconnect_token:
            if reconnect_token == host_tokens.get(partner_a_id):
                return "HOST_A", partner_a_id, reconnect_token
            if reconnect_token == host_tokens.get(partner_b_id):
                return "HOST_B", partner_b_id, reconnect_token

            player = await redis.get_player_by_reconnect_token(room_code, reconnect_token)
            if player is not None:
                return "GUEST", player["player_id"], reconnect_token

        if jwt_user_id:
            if jwt_user_id == partner_a_id and partner_a_id in host_tokens:
                return "HOST_A", partner_a_id, host_tokens[partner_a_id]
            if jwt_user_id == partner_b_id and partner_b_id in host_tokens:
                return "HOST_B", partner_b_id, host_tokens[partner_b_id]

        return None

    @staticmethod
    async def build_state_snapshot(
        redis: RedisManager,
        room_code: str,
        role: ParticipantRole,
        participant_id: str,
    ) -> StateSnapshotPayload | None:
        """Build a complete Redis-hydrated STATE_SNAPSHOT for instant reconnect recovery."""
        normalized_code = room_code.strip().upper()
        state = await redis.get_room_state(normalized_code)
        if state is None:
            return None

        now = utc_now()
        phase_str = state.get("phase", RoomPhase.LOBBY.value)
        phase = RoomPhase(phase_str)
        deck = state.get("deck") or DEFAULT_STARTER_DECK
        round_index = int(state.get("round_index", 0))

        current_question: dict[str, Any] | None = None
        if phase in (
            RoomPhase.QUESTION,
            RoomPhase.LOCKED,
            RoomPhase.REVEAL,
            RoomPhase.LEADERBOARD,
        ) and 0 <= round_index < len(deck):
            include_answer = phase in (RoomPhase.REVEAL, RoomPhase.LEADERBOARD)
            current_question = QuestionItem(**deck[round_index]).to_public_dict(
                include_answer=include_answer
            )

        players = await redis.get_all_players(normalized_code)
        scores = _sorted_leaderboard(players)

        already_answered = False
        my_answer: int | None = None
        if role == "GUEST":
            ans = await redis.get_player_answer(normalized_code, round_index, participant_id)
            if ans is not None:
                already_answered = True
                my_answer = int(ans["option_index"])

        reveal_data = (
            state.get("last_reveal_data")
            if phase in (RoomPhase.REVEAL, RoomPhase.LEADERBOARD)
            else None
        )

        return StateSnapshotPayload(
            role=role,
            participant_id=participant_id,
            room_code=normalized_code,
            couple_name=state.get("couple_name"),
            theme=state.get("theme", "midnight_neon"),
            host_pass_enabled=bool(state.get("host_pass_enabled", False)),
            phase=phase,
            state_version=int(state.get("state_version", 1)),
            round_index=round_index,
            total_rounds=len(deck),
            server_now=now,
            round_end_timestamp=_parse_iso(state.get("round_end_timestamp")),
            remaining_ms=_compute_remaining_ms(phase_str, state.get("round_end_timestamp"), now),
            current_question=current_question,
            active_modifiers=state.get(
                "active_modifiers", {"double_points": False, "veto_used": False}
            ),
            scores=scores,
            already_answered=already_answered,
            my_answer=my_answer,
            reveal_data=reveal_data,
        )

    @staticmethod
    def _is_idempotent_duplicate(
        action: str,
        expected_version: int,
        winning_state: dict[str, Any],
    ) -> bool:
        """Detect if a concurrent co-host tap already executed the exact intended transition."""
        winning_version = int(winning_state.get("state_version", 0))
        if winning_version != expected_version + 1:
            return False
        winning_phase = winning_state.get("phase")
        target_phases_by_action: dict[str, set[str]] = {
            "START_GAME": {RoomPhase.QUESTION.value},
            "LOCK_QUESTION": {RoomPhase.LOCKED.value},
            "REVEAL_ANSWER": {RoomPhase.REVEAL.value},
            "SHOW_LEADERBOARD": {RoomPhase.LEADERBOARD.value},
            "NEXT_QUESTION": {RoomPhase.QUESTION.value, RoomPhase.ENDED.value},
            "TRIGGER_MODIFIER": {RoomPhase.QUESTION.value, RoomPhase.LOBBY.value, RoomPhase.ENDED.value},
        }
        return winning_phase in target_phases_by_action.get(action, set())

    @staticmethod
    async def execute_host_command(
        redis: RedisManager,
        room_code: str,
        actor_id: str,
        role: ParticipantRole,
        cmd: HostCommandPayload,
    ) -> dict[str, Any]:
        """Execute a host_admin command guarded by Redis Lua CAS on state_version."""
        normalized_code = room_code.strip().upper()
        now = utc_now()

        if cmd.action == "HYPE_REACTION":
            emoji = cmd.reaction_emoji or "🔥"
            await redis.publish_room_event(
                normalized_code,
                {
                    "scope": "room_broadcast",
                    "type": "HYPE_REACTION",
                    "from_role": role,
                    "emoji": emoji,
                    "server_now": now.isoformat(),
                },
            )
            return {
                "scope": "host_admin",
                "type": "COMMAND_ACK",
                "action": cmd.action,
                "applied": True,
                "idempotent": False,
                "emoji": emoji,
            }

        state = await redis.get_room_state(normalized_code)
        if state is None:
            raise NotFoundError(f"Room '{normalized_code}' does not exist or has expired.")

        current_version = int(state.get("state_version", 1))
        expected_version = cmd.expected_version if cmd.expected_version is not None else current_version

        # Fast-path check if caller passed an already-superseded version
        if expected_version != current_version:
            if GameEngine._is_idempotent_duplicate(cmd.action, expected_version, state):
                return {
                    "scope": "host_admin",
                    "type": "COMMAND_ACK",
                    "action": cmd.action,
                    "applied": False,
                    "idempotent": True,
                    "state_version": current_version,
                    "phase": state["phase"],
                    "round_index": state.get("round_index", 0),
                    "message": "Transition already applied by co-host.",
                }
            raise ConflictError(
                f"Stale state_version {expected_version}; current version is {current_version}."
            )

        next_state = deepcopy(state)
        deck = next_state.get("deck") or DEFAULT_STARTER_DECK
        next_state["deck"] = deck
        phase = next_state.get("phase", RoomPhase.LOBBY.value)
        round_index = int(next_state.get("round_index", 0))
        settings = get_settings()
        duration_sec = int(
            cmd.question_duration_seconds
            or next_state.get("question_duration_seconds")
            or settings.default_question_duration_seconds
        )
        next_state["question_duration_seconds"] = duration_sec

        updated_players: dict[str, dict[str, Any]] | None = None

        if cmd.action == "START_GAME":
            if phase != RoomPhase.LOBBY.value:
                raise BadRequestError(f"Cannot START_GAME from phase {phase}.")
            next_state["phase"] = RoomPhase.QUESTION.value
            next_state["round_index"] = 0
            next_state["round_start_timestamp"] = now.isoformat()
            next_state["round_end_timestamp"] = (now + timedelta(seconds=duration_sec)).isoformat()
            next_state["last_reveal_data"] = None
            next_state["active_modifiers"] = {"double_points": False, "veto_used": False}

        elif cmd.action == "LOCK_QUESTION":
            if phase != RoomPhase.QUESTION.value:
                raise BadRequestError(f"Cannot LOCK_QUESTION from phase {phase}.")
            next_state["phase"] = RoomPhase.LOCKED.value
            next_state["round_end_timestamp"] = now.isoformat()

        elif cmd.action == "REVEAL_ANSWER":
            if phase not in (RoomPhase.QUESTION.value, RoomPhase.LOCKED.value):
                raise BadRequestError(f"Cannot REVEAL_ANSWER from phase {phase}.")

            question = QuestionItem(**deck[round_index])
            answers = await redis.get_round_answers(normalized_code, round_index)
            players = await redis.get_all_players(normalized_code)

            option_counts = [0 for _ in question.options]
            for ans in answers.values():
                idx = int(ans["option_index"])
                if 0 <= idx < len(option_counts):
                    option_counts[idx] += 1

            # Determine winning option for consensus ('more_likely') or factual rounds
            effective_correct = question.correct_option
            if effective_correct is None and sum(option_counts) > 0:
                effective_correct = max(range(len(option_counts)), key=lambda i: option_counts[i])

            double_active = bool(next_state.get("active_modifiers", {}).get("double_points", False))
            multiplier = 2 if double_active else 1
            total_ms = max(1000, duration_sec * 1000)

            round_awards: dict[str, int] = {}
            updated_players = deepcopy(players)
            for pid, ans in answers.items():
                if pid not in updated_players:
                    continue
                is_correct = effective_correct is not None and int(ans["option_index"]) == effective_correct
                if is_correct:
                    rem_ms = max(0, int(ans.get("remaining_ms", 0)))
                    points = (500 + round(500 * min(1.0, rem_ms / total_ms))) * multiplier
                else:
                    points = 0
                updated_players[pid]["score"] = int(updated_players[pid].get("score", 0)) + points
                round_awards[pid] = points

            reveal_data = {
                "round_index": round_index,
                "correct_option": effective_correct,
                "is_consensus_round": question.correct_option is None,
                "explanation": question.explanation,
                "option_counts": option_counts,
                "double_points_applied": double_active,
                "round_awards": round_awards,
            }
            next_state["phase"] = RoomPhase.REVEAL.value
            next_state["round_end_timestamp"] = now.isoformat()
            next_state["last_reveal_data"] = reveal_data

        elif cmd.action == "SHOW_LEADERBOARD":
            if phase != RoomPhase.REVEAL.value:
                raise BadRequestError(f"Cannot SHOW_LEADERBOARD from phase {phase}.")
            next_state["phase"] = RoomPhase.LEADERBOARD.value

        elif cmd.action == "NEXT_QUESTION":
            if phase not in (RoomPhase.REVEAL.value, RoomPhase.LEADERBOARD.value):
                raise BadRequestError(f"Cannot NEXT_QUESTION from phase {phase}.")
            next_idx = round_index + 1
            if next_idx < len(deck):
                next_state["phase"] = RoomPhase.QUESTION.value
                next_state["round_index"] = next_idx
                next_state["round_start_timestamp"] = now.isoformat()
                next_state["round_end_timestamp"] = (
                    now + timedelta(seconds=duration_sec)
                ).isoformat()
                next_state["last_reveal_data"] = None
                modifiers = next_state.get("active_modifiers", {})
                modifiers["double_points"] = False
                next_state["active_modifiers"] = modifiers
            else:
                next_state["phase"] = RoomPhase.ENDED.value
                next_state["round_end_timestamp"] = None

        elif cmd.action == "TRIGGER_MODIFIER":
            if cmd.modifier is None:
                raise BadRequestError("modifier field is required for TRIGGER_MODIFIER.")
            modifiers = dict(next_state.get("active_modifiers", {}))
            if cmd.modifier == "DOUBLE_POINTS":
                if phase not in (RoomPhase.LOBBY.value, RoomPhase.QUESTION.value):
                    raise BadRequestError("DOUBLE_POINTS can only be activated in LOBBY or QUESTION.")
                modifiers["double_points"] = True
                next_state["active_modifiers"] = modifiers
            elif cmd.modifier == "COUPLE_VETO":
                if phase != RoomPhase.QUESTION.value:
                    raise BadRequestError("COUPLE_VETO can only be triggered during a QUESTION.")
                if modifiers.get("veto_used"):
                    raise ConflictError("Couple Veto has already been used in this party game.")
                modifiers["veto_used"] = True
                modifiers["double_points"] = False
                next_state["active_modifiers"] = modifiers
                next_idx = round_index + 1
                if next_idx < len(deck):
                    next_state["round_index"] = next_idx
                    next_state["round_start_timestamp"] = now.isoformat()
                    next_state["round_end_timestamp"] = (
                        now + timedelta(seconds=duration_sec)
                    ).isoformat()
                    next_state["last_reveal_data"] = None
                else:
                    next_state["phase"] = RoomPhase.ENDED.value
                    next_state["round_end_timestamp"] = None

        next_state["state_version"] = expected_version + 1
        next_state["last_actor_id"] = actor_id
        next_state["last_actor_role"] = role

        applied, new_version, winning_state = await redis.cas_update_room_state(
            normalized_code,
            expected_version=expected_version,
            new_state=next_state,
        )

        if not applied:
            if winning_state is None:
                raise NotFoundError(f"Room '{normalized_code}' expired during transition.")
            if GameEngine._is_idempotent_duplicate(cmd.action, expected_version, winning_state):
                return {
                    "scope": "host_admin",
                    "type": "COMMAND_ACK",
                    "action": cmd.action,
                    "applied": False,
                    "idempotent": True,
                    "state_version": new_version,
                    "phase": winning_state["phase"],
                    "round_index": winning_state.get("round_index", 0),
                    "message": "Transition already applied by co-host.",
                }
            raise ConflictError(
                f"Concurrent update detected; current version is {new_version}."
            )

        # Persist score updates ONLY for the winning Lua CAS transition
        if updated_players is not None:
            await redis.save_players_bulk(normalized_code, updated_players)
            players_snapshot = updated_players
        else:
            players_snapshot = await redis.get_all_players(normalized_code)

        # Build sanitized room_broadcast payload
        final_phase = next_state["phase"]
        final_round_index = int(next_state.get("round_index", 0))
        public_question: dict[str, Any] | None = None
        if final_phase in (
            RoomPhase.QUESTION.value,
            RoomPhase.LOCKED.value,
            RoomPhase.REVEAL.value,
            RoomPhase.LEADERBOARD.value,
        ) and 0 <= final_round_index < len(deck):
            include_answer = final_phase in (RoomPhase.REVEAL.value, RoomPhase.LEADERBOARD.value)
            public_question = QuestionItem(**deck[final_round_index]).to_public_dict(
                include_answer=include_answer
            )

        broadcast_event = {
            "scope": "room_broadcast",
            "type": "GAME_STATE_UPDATED",
            "triggered_by": role,
            "action": cmd.action,
            "room_code": normalized_code,
            "phase": final_phase,
            "state_version": new_version,
            "round_index": final_round_index,
            "total_rounds": len(deck),
            "server_now": now.isoformat(),
            "round_end_timestamp": next_state.get("round_end_timestamp"),
            "remaining_ms": _compute_remaining_ms(
                final_phase, next_state.get("round_end_timestamp"), now
            ),
            "current_question": public_question,
            "active_modifiers": next_state.get("active_modifiers", {}),
            "scores": [e.model_dump() for e in _sorted_leaderboard(players_snapshot)],
            "reveal_data": next_state.get("last_reveal_data")
            if final_phase in (RoomPhase.REVEAL.value, RoomPhase.LEADERBOARD.value)
            else None,
        }
        await redis.publish_room_event(normalized_code, broadcast_event)

        return {
            "scope": "host_admin",
            "type": "COMMAND_ACK",
            "action": cmd.action,
            "applied": True,
            "idempotent": False,
            "state_version": new_version,
            "phase": final_phase,
            "round_index": final_round_index,
        }

    @staticmethod
    async def submit_player_answer(
        redis: RedisManager,
        room_code: str,
        player_id: str,
        payload: PlayerSubmitPayload,
    ) -> dict[str, Any]:
        """Validate and isolate a guest's answer submission against server UTC deadline."""
        normalized_code = room_code.strip().upper()
        server_now = utc_now()

        state = await redis.get_room_state(normalized_code)
        if state is None:
            raise NotFoundError(f"Room '{normalized_code}' does not exist or has expired.")

        if state.get("phase") != RoomPhase.QUESTION.value:
            raise BadRequestError(
                "Submissions are closed because the room is not in QUESTION phase.",
            )

        round_index = int(state.get("round_index", 0))
        if payload.round_index is not None and payload.round_index != round_index:
            raise ConflictError(
                f"Submission round mismatch: expected {round_index}, got {payload.round_index}."
            )

        round_end_dt = _parse_iso(state.get("round_end_timestamp"))
        if round_end_dt is None or server_now > round_end_dt:
            return {
                "scope": "player_submit",
                "type": "ERROR",
                "code": "ROUND_EXPIRED",
                "detail": "Answer rejected: server timestamp exceeded round_end_timestamp.",
                "server_now": server_now.isoformat(),
                "round_end_timestamp": state.get("round_end_timestamp"),
            }

        deck = state.get("deck") or DEFAULT_STARTER_DECK
        question = QuestionItem(**deck[round_index])
        if payload.option_index >= len(question.options):
            raise BadRequestError("Selected option_index is out of bounds.")

        remaining_ms = max(0, int((round_end_dt - server_now).total_seconds() * 1000))
        answer_record = {
            "player_id": player_id,
            "option_index": payload.option_index,
            "submitted_at": server_now.isoformat(),
            "remaining_ms": remaining_ms,
        }
        inserted = await redis.submit_answer_if_absent(
            normalized_code,
            round_index,
            player_id,
            answer_record,
        )
        if not inserted:
            return {
                "scope": "player_submit",
                "type": "ERROR",
                "code": "ALREADY_ANSWERED",
                "detail": "You have already submitted an answer for this round.",
            }

        # Broadcast anonymous progress count only (never leak option choices before REVEAL)
        answers = await redis.get_round_answers(normalized_code, round_index)
        total_players = await redis.get_player_count(normalized_code)
        await redis.publish_room_event(
            normalized_code,
            {
                "scope": "room_broadcast",
                "type": "SUBMISSION_PROGRESS",
                "round_index": round_index,
                "answered_count": len(answers),
                "total_players": total_players,
                "server_now": server_now.isoformat(),
            },
        )

        return {
            "scope": "player_submit",
            "type": "ANSWER_ACCEPTED",
            "round_index": round_index,
            "option_index": payload.option_index,
            "remaining_ms": remaining_ms,
            "server_now": server_now.isoformat(),
        }
