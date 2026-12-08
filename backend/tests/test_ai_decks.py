from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.couple import Couple
from app.schemas.couple import CoupleProfileTraits
from app.schemas.deck import AIGeneratedQuestion, AIPartyDeckOutput
from app.services.ai_deck_service import AIDeckService, compute_prompt_hash


def test_prompt_hash_is_stable_and_normalizes_excluded_theme_order() -> None:
    couple_id = uuid4()
    traits = CoupleProfileTraits(humor_style="filmy", shared_topics=["chai", "travel"])

    first = compute_prompt_hash(couple_id, traits, ["  road trip  "], ["chai", "bollywood"], 6)
    reordered = compute_prompt_hash(
        couple_id,
        traits,
        ["road trip"],
        ["bollywood", "chai", "chai"],
        6,
    )

    assert first == reordered


def test_prompt_hash_changes_when_generation_inputs_change() -> None:
    couple_id = uuid4()
    base = CoupleProfileTraits(humor_style="filmy", shared_topics=["chai"])
    changed = CoupleProfileTraits(humor_style="wholesome", shared_topics=["chai"])

    assert compute_prompt_hash(couple_id, base, [], [], 6) != compute_prompt_hash(
        couple_id, changed, [], [], 6
    )


def test_structured_deck_requires_an_answer_for_trivia() -> None:
    with pytest.raises(ValidationError):
        AIGeneratedQuestion(
            round_type="trivia",
            prompt="Which film features this famous line?",
            options=["A", "B", "C", "D"],
            correct_option=None,
            explanation="A short explanation.",
            theme_tag="bollywood",
        )


def test_structured_deck_clears_answer_for_more_likely_round() -> None:
    question = AIGeneratedQuestion(
        round_type="more_likely",
        prompt="Who is most likely to order late-night kulfi?",
        options=["A", "B", "C", "D"],
        correct_option=2,
        explanation="The room decides together.",
        theme_tag="food",
    )

    assert question.correct_option is None
    assert AIPartyDeckOutput(questions=[question, question, question]).questions[0] == question


def test_offline_fallback_returns_valid_clean_questions_and_avoids_excluded_themes() -> None:
    couple = Couple(couple_name="Aarav & Meera")
    traits = CoupleProfileTraits(spice_level="clean", shared_topics=["road trips"])
    deck = AIDeckService._generate_deterministic_fallback(
        couple=couple,
        traits=traits,
        past_answers=["always stop for chai"],
        excluded_themes={"bollywood_90s", "chai_culture", "indian_indie_music"},
        excluded_hashes=set(),
        round_count=6,
    )

    assert len(deck.questions) == 6
    assert all(question.theme_tag not in {"bollywood_90s", "chai_culture", "indian_indie_music"} for question in deck.questions)
    assert all(question.round_type in {"trivia", "know_us", "more_likely"} for question in deck.questions)
