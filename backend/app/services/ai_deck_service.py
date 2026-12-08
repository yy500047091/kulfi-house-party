import hashlib
import logging
import secrets
from copy import deepcopy
from typing import Any
from uuid import UUID, uuid4

import orjson
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import utc_now
from app.models.couple import Couple
from app.models.deck import CoupleQuestionHistory, PartyDeck
from app.schemas.couple import CoupleProfileTraits
from app.schemas.deck import (
    AIGeneratedQuestion,
    AIPartyDeckOutput,
    DeckAttachResponse,
    DeckGenerateRequest,
    PartyDeckResponse,
)
from app.schemas.game import QuestionItem, RoomPhase
from app.services.couple_service import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.services.redis_manager import RedisManager

logger = logging.getLogger(__name__)

DECK_CACHE_TTL_SECONDS = 60 * 60 * 24  # 24 hours

SYSTEM_PROMPT = (
    "You are the showrunner for 'Kulfi House Party', a live couple-hosted social trivia game "
    "inspired by Jackbox.tv and Indian pop culture. Generate witty, crisp, zero-cringe party "
    "questions across three round types: 'trivia' (factual pop-culture/shared-interest trivia with "
    "correct_option 0..3), 'know_us' (how well guests know the couple with correct_option 0..3), "
    "and 'more_likely' (hilarious superlative vote among friends with correct_option=null). "
    "Strictly obey all negative constraints so previously played themes are NEVER repeated."
)


# Curated multi-genre fallback bank used offline, in CI, or if external LLM keys are absent.
FALLBACK_QUESTION_BANK: list[dict[str, Any]] = [
    # --- TRIVIA ---
    {
        "round_type": "trivia",
        "spice": "clean",
        "theme_tag": "bollywood_90s",
        "prompt": "Which iconic 1998 Bollywood film made 'Kuch kuch hota hai, tum nahi samjhoge' a generational catchphrase?",
        "options": [
            "Kuch Kuch Hota Hai",
            "Dil To Pagal Hai",
            "Mohabbatein",
            "Kabhi Haan Kabhi Naa",
        ],
        "correct_option": 0,
        "explanation": "Rahul (SRK) delivers this line to Anjali in Karan Johar's 1998 directorial debut.",
    },
    {
        "round_type": "trivia",
        "spice": "clean",
        "theme_tag": "chai_culture",
        "prompt": "What classic Mumbai street-style tea gets boiled aggressively with crushed ginger, cardamom, and milk?",
        "options": ["Cutting Chai", "Kahwa", "Nilgiri Oolong", "Matcha Latte"],
        "correct_option": 0,
        "explanation": "Cutting Chai is served in half-filled glasses for fast, punchy tapri breaks.",
    },
    {
        "round_type": "trivia",
        "spice": "clean",
        "theme_tag": "indian_indie_music",
        "prompt": "Which indie duo broke the internet with 'Cold/Mess' starring Jim Sarbh and Zoya Hussain?",
        "options": ["Prateek Kuhad", "When Chai Met Toast", "The Local Train", "Ritviz"],
        "correct_option": 0,
        "explanation": "Prateek Kuhad's 'Cold/Mess' (2018) became an iconic indie heartbreak anthem.",
    },
    {
        "round_type": "trivia",
        "spice": "clean",
        "theme_tag": "cricket_ipl",
        "prompt": "Which IPL franchise famously uses the Tamil battle cry 'Whistle Podu'?",
        "options": [
            "Chennai Super Kings",
            "Mumbai Indians",
            "Royal Challengers Bengaluru",
            "Kolkata Knight Riders",
        ],
        "correct_option": 0,
        "explanation": "CSK's yellow army turns Chepauk into a sea of whistles every season.",
    },
    {
        "round_type": "trivia",
        "spice": "mild",
        "theme_tag": "late_night_street_food",
        "prompt": "At 1 AM outside a house party, which dish is famously known as Mumbai's unofficial burger?",
        "options": ["Vada Pav", "Dabeli", "Pav Bhaji", "Kheema Pav"],
        "correct_option": 0,
        "explanation": "A garma-garam Vada Pav with dry garlic chutney is undefeated at midnight.",
    },
    {
        "round_type": "trivia",
        "spice": "spicy",
        "theme_tag": "bollywood_gossip",
        "prompt": "Which talk-show couch is infamous in Bollywood for turning harmless rapid-fire rounds into headline chaos?",
        "options": [
            "Koffee with Karan",
            "Rendezvous with Simi Garewal",
            "Jeena Isi Ka Naam Hai",
            "Comedy Nights",
        ],
        "correct_option": 0,
        "explanation": "The Koffee hamper has caused more celebrity PR pivots than any award show.",
    },
    # --- HOW WELL DO YOU KNOW US? ---
    {
        "round_type": "know_us",
        "spice": "clean",
        "theme_tag": "couple_road_trip",
        "prompt": "When {couple} hit the highway on a weekend trip, who secretly controls the playlist 90% of the time?",
        "options": [
            "Whoever grabs the aux cord first",
            "Strict turn-by-turn democracy",
            "Only 2000s Bollywood bangers",
            "Podcasts until somebody falls asleep",
        ],
        "correct_option": 0,
        "explanation": "Aux-cord diplomacy is delicate—first plug wins DJ privileges.",
    },
    {
        "round_type": "know_us",
        "spice": "clean",
        "theme_tag": "couple_food_delivery",
        "prompt": "On a lazy Sunday night, what breaks the tie when {couple} cannot agree on dinner?",
        "options": [
            "Ordering two completely different cuisines",
            "Coin flip on food delivery apps",
            "Maggi + grilled cheese emergency backup",
            "Scrolling menus for 45 minutes then ordering biryani",
        ],
        "correct_option": 3,
        "explanation": "Endless menu scrolling almost always ends with trusted biryani.",
    },
    {
        "round_type": "know_us",
        "spice": "mild",
        "theme_tag": "couple_texting_style",
        "prompt": "Which texting habit guarantees an instant reply between {couple}?",
        "options": [
            "Sending a 4-minute voice note",
            "Dropping a single '?' after 20 minutes",
            "Sending three memes in a row",
            "Typing 'We need to talk' about dinner plans",
        ],
        "correct_option": 2,
        "explanation": "Memes are the true universal love language.",
    },
    {
        "round_type": "know_us",
        "spice": "clean",
        "theme_tag": "couple_travel_packing",
        "prompt": "Ten minutes before leaving for the airport, what is {couple}'s classic pre-flight panic?",
        "options": [
            "Triple-checking passports and chargers",
            "Sitting on a suitcase to zip it shut",
            "Brewing one last cup of chai",
            "Calling the cab while still picking shoes",
        ],
        "correct_option": 0,
        "explanation": "The sacred passport-charger pat-down happens at least three times.",
    },
    {
        "round_type": "know_us",
        "spice": "spicy",
        "theme_tag": "couple_pet_peeves",
        "prompt": "What minor domestic crime causes the loudest dramatic sigh in {couple}'s home?",
        "options": [
            "Leaving 2% milk in the carton",
            "Watching the next episode solo",
            "Wet towel on the bed",
            "Forgetting to plug in the phone at 4%",
        ],
        "correct_option": 1,
        "explanation": "Solo-watching a shared series is high treason in modern relationships.",
    },
    {
        "round_type": "know_us",
        "spice": "mild",
        "theme_tag": "couple_coffee_tea",
        "prompt": "What is {couple}'s go-to fuel while prepping for friends coming over?",
        "options": [
            "Strong filter coffee or adrak chai",
            "Iced matcha",
            "Sparkling water",
            "Zero caffeine, pure panic",
        ],
        "correct_option": 0,
        "explanation": "A fresh brew powers every pre-party kitchen sprint.",
    },
    # --- WHO'S MORE LIKELY TO ---
    {
        "round_type": "more_likely",
        "spice": "clean",
        "theme_tag": "party_aux_takeover",
        "prompt": "Who in this room is most likely to hijack the speaker and queue 2006 Emraan Hashmi hits?",
        "options": [
            "One of the co-hosts",
            "The friend sitting nearest the snacks",
            "The quietest guest after 11 PM",
            "Everyone simultaneously",
        ],
        "correct_option": None,
        "explanation": "Majority vote wins! Nostalgic Bollywood bangers unite every party.",
    },
    {
        "round_type": "more_likely",
        "spice": "clean",
        "theme_tag": "midnight_biryani_order",
        "prompt": "Who is most likely to convince the entire group to order extra dessert at 1:30 AM?",
        "options": [
            "The co-host who skipped dinner",
            "The friend tracking delivery ETA every 30s",
            "The 'I'm full, just one bite' friend",
            "The group chat instigator",
        ],
        "correct_option": None,
        "explanation": "The 'just one bite' friend always finishes half the tub.",
    },
    {
        "round_type": "more_likely",
        "spice": "mild",
        "theme_tag": "dramatic_monologue",
        "prompt": "If this party turned into a Dharma Productions film, who would deliver the rain-soaked monologue?",
        "options": [
            "Partner A without hesitation",
            "Partner B with background violins",
            "The friend holding the chai cup",
            "Nobody—we'd all start laughing",
        ],
        "correct_option": None,
        "explanation": "Every house party has one person born for slow-motion drama.",
    },
    {
        "round_type": "more_likely",
        "spice": "spicy",
        "theme_tag": "dating_app_stories",
        "prompt": "Who is most likely to spill a legendary awkward first-date story tonight?",
        "options": [
            "The friend who 'doesn't do drama'",
            "The hopeless romantic",
            "Both co-hosts roasting each other",
            "The friend who brought screenshots",
        ],
        "correct_option": None,
        "explanation": "The friend with receipts always steals the round.",
    },
    {
        "round_type": "more_likely",
        "spice": "clean",
        "theme_tag": "group_trip_planner",
        "prompt": "Who makes a color-coded Google Sheet for a 3-day Goa trip that nobody follows?",
        "options": [
            "The Type-A itinerary captain",
            "The co-host who booked flights 6 months early",
            "The friend who still asks 'wait, what date?'",
            "Nobody—we wing every Goa trip",
        ],
        "correct_option": None,
        "explanation": "Every Goa spreadsheet meets its match on day one.",
    },
    {
        "round_type": "more_likely",
        "spice": "spicy",
        "theme_tag": "spicy_truth_dare",
        "prompt": "Who is most likely to trigger Couple Veto if a question gets a little too revealing?",
        "options": [
            "Partner A immediately",
            "Partner B with a poker face",
            "Both co-hosts reaching for the button",
            "The guests cheering them on",
        ],
        "correct_option": None,
        "explanation": "Couple Veto exists for moments just like this!",
    },
]


def compute_question_hash(prompt: str, theme_tag: str) -> str:
    """Compute a stable SHA-256 fingerprint for anti-fatigue deduplication."""
    normalized = f"{theme_tag.strip().lower()}::{ ' '.join(prompt.strip().lower().split()) }"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def compute_prompt_hash(
    couple_id: UUID,
    traits: CoupleProfileTraits,
    past_answers: list[str],
    excluded_themes: list[str],
    round_count: int,
    variation_seed: str | None = None,
) -> str:
    """Deterministic SHA-256 cache key incorporating traits AND active negative constraints."""
    canonical = {
        "couple_id": str(couple_id),
        "traits": traits.model_dump(),
        "past_answers": [a.strip() for a in past_answers if a.strip()],
        "excluded_themes": sorted(set(excluded_themes)),
        "round_count": round_count,
        "variation_seed": variation_seed,
    }
    return hashlib.sha256(orjson.dumps(canonical, option=orjson.OPT_SORT_KEYS)).hexdigest()


def _to_question_items(raw_questions: list[dict[str, Any]]) -> list[QuestionItem]:
    return [QuestionItem(**q) for q in raw_questions]


class AIDeckService:
    """Async AI Party Deck generator with strict Pydantic outputs, L1/L2 caching, and dedup."""

    @staticmethod
    def _resolve_traits(couple: Couple, override: CoupleProfileTraits | None) -> CoupleProfileTraits:
        if override is not None:
            return override
        if couple.profile_traits:
            try:
                return CoupleProfileTraits(**couple.profile_traits)
            except Exception:
                pass
        return CoupleProfileTraits()

    @staticmethod
    async def _get_exclusion_history(
        db: AsyncSession,
        couple_id: UUID,
        limit: int = 120,
    ) -> tuple[list[str], set[str]]:
        stmt = (
            select(CoupleQuestionHistory.theme_tag, CoupleQuestionHistory.question_hash)
            .where(CoupleQuestionHistory.couple_id == couple_id)
            .order_by(CoupleQuestionHistory.served_at.desc())
            .limit(limit)
        )
        rows = (await db.execute(stmt)).all()
        themes = sorted({row[0] for row in rows})
        hashes = {row[1] for row in rows}
        return themes, hashes

    @staticmethod
    def _build_llm_prompt(
        couple: Couple,
        traits: CoupleProfileTraits,
        past_answers: list[str],
        excluded_themes: list[str],
        round_count: int,
    ) -> str:
        topics = ", ".join(traits.shared_topics) if traits.shared_topics else "food, travel, inside jokes"
        past_ctx = "; ".join(past_answers) if past_answers else "None provided"
        neg_constraints = ", ".join(excluded_themes) if excluded_themes else "None yet"
        return (
            f"Create a {round_count}-question party deck for couple '{couple.couple_name or 'The Co-Hosts'}'.\n"
            f"- Humor style: {traits.humor_style}\n"
            f"- Spice filter: {traits.spice_level}\n"
            f"- Shared topics: {topics}\n"
            f"- Include Indian pop culture flavor: {traits.indian_pop_culture}\n"
            f"- Past couple answers/lore to weave in: {past_ctx}\n"
            f"- Mix round_type evenly across 'trivia', 'know_us', and 'more_likely'.\n"
            f"- NEGATIVE CONSTRAINTS (NEVER reuse or closely paraphrase these theme_tags): {neg_constraints}\n"
        )

    @staticmethod
    async def _call_gemini(prompt_text: str, model_name: str, api_key: str) -> AIPartyDeckOutput:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        response = await client.aio.models.generate_content(
            model=model_name,
            contents=prompt_text,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=AIPartyDeckOutput,
                temperature=0.85,
            ),
        )
        if not response.text:
            raise RuntimeError("Gemini returned an empty response body.")
        return AIPartyDeckOutput.model_validate_json(response.text)

    @staticmethod
    async def _call_openai(prompt_text: str, model_name: str, api_key: str) -> AIPartyDeckOutput:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=api_key)
        resolved_model = model_name if "gpt" in model_name.lower() else "gpt-4o-mini"
        completion = await client.beta.chat.completions.parse(
            model=resolved_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt_text},
            ],
            response_format=AIPartyDeckOutput,
            temperature=0.85,
        )
        parsed = completion.choices[0].message.parsed
        if parsed is None:
            raise RuntimeError("OpenAI structured output returned None.")
        return parsed

    @staticmethod
    def _generate_deterministic_fallback(
        couple: Couple,
        traits: CoupleProfileTraits,
        past_answers: list[str],
        excluded_themes: set[str],
        excluded_hashes: set[str],
        round_count: int,
    ) -> AIPartyDeckOutput:
        """Offline/CI-safe deterministic generator honoring spice filter, traits, and anti-fatigue."""
        couple_label = couple.couple_name or "the co-hosts"
        allowed_spice = {"clean"}
        if traits.spice_level == "mild":
            allowed_spice.add("mild")
        elif traits.spice_level == "spicy":
            allowed_spice.update({"mild", "spicy"})

        candidates: list[dict[str, Any]] = []
        for item in FALLBACK_QUESTION_BANK:
            if item["spice"] not in allowed_spice:
                continue
            rendered_prompt = item["prompt"].format(couple=couple_label)
            q_hash = compute_question_hash(rendered_prompt, item["theme_tag"])
            if item["theme_tag"] in excluded_themes or q_hash in excluded_hashes:
                continue
            candidate = deepcopy(item)
            candidate["prompt"] = rendered_prompt
            candidates.append(candidate)

        # If a couple exhausts every curated theme over months of play, allow fresh topic remix
        if len(candidates) < round_count:
            topic_label = traits.shared_topics[0] if traits.shared_topics else "midnight chai"
            lore_hint = past_answers[0] if past_answers else "their signature inside joke"
            for idx in range(round_count - len(candidates)):
                rt = ("trivia", "know_us", "more_likely")[idx % 3]
                candidates.append(
                    {
                        "round_type": rt,
                        "theme_tag": f"remix_{topic_label.lower().replace(' ', '_')}_{idx}_{secrets.token_hex(2)}",
                        "prompt": (
                            f"Bonus {traits.humor_style} round for {couple_label}: "
                            f"how does '{lore_hint}' connect to {topic_label}?"
                        ),
                        "options": [
                            f"Classic {topic_label} obsession",
                            "Started during a chaotic road trip",
                            "Purely an inside joke from last year",
                            "Both co-hosts deny everything",
                        ],
                        "correct_option": None if rt == "more_likely" else 0,
                        "explanation": f"Tailored from {couple_label}'s shared profile traits ({traits.humor_style}).",
                    }
                )

        # Balance selection across trivia, know_us, and more_likely rounds
        buckets: dict[str, list[dict[str, Any]]] = {"trivia": [], "know_us": [], "more_likely": []}
        for c in candidates:
            buckets[c["round_type"]].append(c)

        selected: list[AIGeneratedQuestion] = []
        order = ("trivia", "know_us", "more_likely")
        cursor = 0
        while len(selected) < round_count and any(buckets.values()):
            rt = order[cursor % 3]
            cursor += 1
            if not buckets[rt]:
                continue
            picked = buckets[rt].pop(0)
            selected.append(
                AIGeneratedQuestion(
                    round_type=picked["round_type"],
                    prompt=picked["prompt"],
                    options=picked["options"],
                    correct_option=picked["correct_option"],
                    explanation=picked["explanation"],
                    theme_tag=picked["theme_tag"],
                )
            )

        return AIPartyDeckOutput(questions=selected)

    @staticmethod
    async def generate_or_get_deck(
        db: AsyncSession,
        redis: RedisManager,
        couple: Couple,
        payload: DeckGenerateRequest,
    ) -> PartyDeckResponse:
        """Generate or retrieve a cached AI deck using L1 Redis -> L2 Postgres -> LLM/Fallback."""
        settings = get_settings()
        traits = AIDeckService._resolve_traits(couple, payload.traits)
        excluded_themes, excluded_hashes = await AIDeckService._get_exclusion_history(db, couple.id)

        variation_seed = secrets.token_hex(4) if payload.force_regenerate else None
        prompt_hash = compute_prompt_hash(
            couple_id=couple.id,
            traits=traits,
            past_answers=payload.past_answers,
            excluded_themes=excluded_themes,
            round_count=payload.round_count,
            variation_seed=variation_seed,
        )
        cache_key = redis.deck_cache_key(str(couple.id), prompt_hash)

        # 1. Check L1 Redis cache first (sub-millisecond)
        if not payload.force_regenerate:
            raw_cached = await redis.client.get(cache_key)
            if raw_cached is not None:
                cached = orjson.loads(raw_cached)
                if payload.room_code:
                    await AIDeckService.attach_deck_to_room(
                        db=db,
                        redis=redis,
                        couple=couple,
                        deck_id=UUID(cached["deck_id"]),
                        room_code=payload.room_code,
                    )
                    cached["attached_room_code"] = payload.room_code.strip().upper()
                return PartyDeckResponse(
                    deck_id=UUID(cached["deck_id"]),
                    couple_id=couple.id,
                    prompt_hash=prompt_hash,
                    provider=cached["provider"],
                    model_name=cached["model_name"],
                    cache_hit=True,
                    cache_tier="redis_l1",
                    excluded_themes_count=len(excluded_themes),
                    attached_room_code=cached.get("attached_room_code"),
                    questions=_to_question_items(cached["questions"]),
                    created_at=cached["created_at"],
                )

            # 2. Check L2 PostgreSQL cache and rehydrate Redis L1
            existing_deck = await db.scalar(
                select(PartyDeck).where(
                    PartyDeck.couple_id == couple.id,
                    PartyDeck.prompt_hash == prompt_hash,
                )
            )
            if existing_deck is not None:
                l1_payload = {
                    "deck_id": str(existing_deck.id),
                    "provider": existing_deck.provider,
                    "model_name": existing_deck.model_name,
                    "attached_room_code": existing_deck.attached_room_code,
                    "questions": existing_deck.questions,
                    "created_at": existing_deck.created_at.isoformat(),
                }
                await redis.client.set(cache_key, orjson.dumps(l1_payload), ex=DECK_CACHE_TTL_SECONDS)
                if payload.room_code:
                    await AIDeckService.attach_deck_to_room(
                        db=db,
                        redis=redis,
                        couple=couple,
                        deck_id=existing_deck.id,
                        room_code=payload.room_code,
                    )
                    existing_deck.attached_room_code = payload.room_code.strip().upper()
                return PartyDeckResponse(
                    deck_id=existing_deck.id,
                    couple_id=couple.id,
                    prompt_hash=prompt_hash,
                    provider=existing_deck.provider,
                    model_name=existing_deck.model_name,
                    cache_hit=True,
                    cache_tier="postgres_l2",
                    excluded_themes_count=len(excluded_themes),
                    attached_room_code=existing_deck.attached_room_code,
                    questions=_to_question_items(existing_deck.questions),
                    created_at=existing_deck.created_at,
                )

        # 3. Fresh generation via configured LLM SDK with strict Pydantic outputs or fallback
        prompt_text = AIDeckService._build_llm_prompt(
            couple=couple,
            traits=traits,
            past_answers=payload.past_answers,
            excluded_themes=excluded_themes,
            round_count=payload.round_count,
        )

        provider = "deterministic_fallback"
        model_name = "kulfi-offline-v1"
        structured_output: AIPartyDeckOutput | None = None

        if settings.llm_provider.lower() == "gemini" and settings.gemini_api_key:
            try:
                structured_output = await AIDeckService._call_gemini(
                    prompt_text, settings.ai_model_name, settings.gemini_api_key
                )
                provider = "gemini"
                model_name = settings.ai_model_name
            except Exception as exc:
                logger.warning("Gemini generation failed; falling back to offline bank: %s", exc)
        elif settings.openai_api_key:
            try:
                structured_output = await AIDeckService._call_openai(
                    prompt_text, settings.ai_model_name, settings.openai_api_key
                )
                provider = "openai"
                model_name = settings.ai_model_name
            except Exception as exc:
                logger.warning("OpenAI generation failed; falling back to offline bank: %s", exc)

        if structured_output is None:
            structured_output = AIDeckService._generate_deterministic_fallback(
                couple=couple,
                traits=traits,
                past_answers=payload.past_answers,
                excluded_themes=set(excluded_themes),
                excluded_hashes=excluded_hashes,
                round_count=payload.round_count,
            )

        serialized_questions: list[dict[str, Any]] = []
        for idx, q in enumerate(structured_output.questions):
            serialized_questions.append(
                {
                    "id": f"ai-{idx + 1}-{uuid4().hex[:6]}",
                    "round_type": q.round_type,
                    "prompt": q.prompt,
                    "options": q.options,
                    "correct_option": q.correct_option,
                    "explanation": q.explanation,
                    "theme_tag": q.theme_tag,
                }
            )

        deck = PartyDeck(
            couple_id=couple.id,
            prompt_hash=prompt_hash,
            provider=provider,
            model_name=model_name,
            traits_snapshot=traits.model_dump(),
            questions=serialized_questions,
            attached_room_code=None,
        )
        db.add(deck)
        await db.commit()
        await db.refresh(deck)

        l1_payload = {
            "deck_id": str(deck.id),
            "provider": deck.provider,
            "model_name": deck.model_name,
            "attached_room_code": None,
            "questions": deck.questions,
            "created_at": deck.created_at.isoformat(),
        }
        await redis.client.set(cache_key, orjson.dumps(l1_payload), ex=DECK_CACHE_TTL_SECONDS)

        if payload.room_code:
            await AIDeckService.attach_deck_to_room(
                db=db,
                redis=redis,
                couple=couple,
                deck_id=deck.id,
                room_code=payload.room_code,
            )
            await db.refresh(deck)
            l1_payload["attached_room_code"] = deck.attached_room_code
            await redis.client.set(cache_key, orjson.dumps(l1_payload), ex=DECK_CACHE_TTL_SECONDS)

        return PartyDeckResponse(
            deck_id=deck.id,
            couple_id=couple.id,
            prompt_hash=prompt_hash,
            provider=deck.provider,
            model_name=deck.model_name,
            cache_hit=False,
            cache_tier="fresh_generation",
            excluded_themes_count=len(excluded_themes),
            attached_room_code=deck.attached_room_code,
            questions=_to_question_items(deck.questions),
            created_at=deck.created_at,
        )

    @staticmethod
    async def attach_deck_to_room(
        db: AsyncSession,
        redis: RedisManager,
        couple: Couple,
        deck_id: UUID,
        room_code: str,
    ) -> DeckAttachResponse:
        """Attach a cached deck to a Redis LOBBY room and record anti-fatigue history."""
        normalized_code = room_code.strip().upper()
        deck = await db.get(PartyDeck, deck_id)
        if deck is None or deck.couple_id != couple.id:
            raise NotFoundError("Party deck not found for your couple.")

        state = await redis.get_room_state(normalized_code)
        if state is None:
            raise NotFoundError(f"Room '{normalized_code}' does not exist or has expired.")
        if str(state.get("couple_id")) != str(couple.id):
            raise ForbiddenError("You can only attach decks to your own couple's Party Room.")
        if state.get("phase") != RoomPhase.LOBBY.value:
            raise BadRequestError("Decks can only be swapped while the room is in LOBBY phase.")

        current_version = int(state.get("state_version", 1))
        next_state = deepcopy(state)
        next_state["deck"] = deck.questions
        next_state["deck_id"] = str(deck.id)
        next_state["total_rounds"] = len(deck.questions)
        next_state["state_version"] = current_version + 1

        applied, new_version, _ = await redis.cas_update_room_state(
            normalized_code,
            expected_version=current_version,
            new_state=next_state,
        )
        if not applied:
            raise ConflictError("Room state changed concurrently while attaching deck; please retry.")

        now = utc_now()
        history_rows = [
            {
                "id": uuid4(),
                "couple_id": couple.id,
                "theme_tag": str(q.get("theme_tag", "general"))[:80],
                "question_hash": compute_question_hash(str(q["prompt"]), str(q.get("theme_tag", "general"))),
                "prompt_preview": str(q["prompt"])[:200],
                "served_at": now,
            }
            for q in deck.questions
        ]
        if history_rows:
            stmt = (
                pg_insert(CoupleQuestionHistory)
                .values(history_rows)
                .on_conflict_do_nothing(constraint="uq_couple_question_history_couple_qhash")
            )
            await db.execute(stmt)

        deck.attached_room_code = normalized_code
        await db.commit()

        await redis.publish_room_event(
            normalized_code,
            {
                "scope": "room_broadcast",
                "type": "DECK_ATTACHED",
                "deck_id": str(deck.id),
                "total_rounds": len(deck.questions),
                "state_version": new_version,
                "server_now": now.isoformat(),
            },
        )

        return DeckAttachResponse(
            room_code=normalized_code,
            deck_id=deck.id,
            total_rounds=len(deck.questions),
            recorded_history_count=len(history_rows),
            state_version=new_version,
        )

    @staticmethod
    async def get_latest_deck(db: AsyncSession, couple_id: UUID) -> PartyDeckResponse:
        deck = await db.scalar(
            select(PartyDeck)
            .where(PartyDeck.couple_id == couple_id)
            .order_by(PartyDeck.created_at.desc())
        )
        if deck is None:
            raise NotFoundError("No generated party decks found for your couple yet.")
        themes, _ = await AIDeckService._get_exclusion_history(db, couple_id)
        return PartyDeckResponse(
            deck_id=deck.id,
            couple_id=couple_id,
            prompt_hash=deck.prompt_hash,
            provider=deck.provider,
            model_name=deck.model_name,
            cache_hit=True,
            cache_tier="postgres_l2",
            excluded_themes_count=len(themes),
            attached_room_code=deck.attached_room_code,
            questions=_to_question_items(deck.questions),
            created_at=deck.created_at,
        )

    @staticmethod
    async def list_question_history(
        db: AsyncSession,
        couple_id: UUID,
    ) -> list[CoupleQuestionHistory]:
        result = await db.scalars(
            select(CoupleQuestionHistory)
            .where(CoupleQuestionHistory.couple_id == couple_id)
            .order_by(CoupleQuestionHistory.served_at.desc())
        )
        return list(result.all())
