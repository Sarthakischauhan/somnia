import uuid
from datetime import UTC, datetime, timedelta

import pytest

from somnia.memory.packing import pack_under_budget
from somnia.memory.ranking import (
    PRIOR_FLOOR,
    RRF_K,
    MemoryCandidateRow,
    fused_relevance,
    prior,
    rank_memories,
    recency_factor,
)
from somnia.memory.tokenizer import TiktokenCounter

NOW = datetime(2026, 10, 15, tzinfo=UTC)


def _row(
    content: str,
    confidence: float,
    age_days: float,
    vector_rank: int | None,
    text_rank: int | None,
    similarity: float = 0.5,
) -> MemoryCandidateRow:
    return MemoryCandidateRow(
        id=uuid.uuid4(),
        type="fact",
        scope="repo",
        content=content,
        confidence=confidence,
        similarity=similarity,
        created_at=NOW - timedelta(days=age_days),
        last_used_at=None,
        vector_rank=vector_rank,
        text_rank=text_rank,
    )


def test_recency_half_life() -> None:
    assert recency_factor(NOW, NOW, 30) == pytest.approx(1.0)
    assert recency_factor(NOW - timedelta(days=30), NOW, 30) == pytest.approx(0.5)
    assert recency_factor(NOW + timedelta(days=1), NOW, 30) == pytest.approx(1.0)


def test_fused_relevance_is_normalised_reciprocal_rank_fusion() -> None:
    assert fused_relevance(1, 1) == pytest.approx(1.0)
    assert fused_relevance(1, None) == pytest.approx(0.5)
    assert fused_relevance(None, None) == 0.0
    both = (1 / (RRF_K + 3) + 1 / (RRF_K + 5)) / (2 / (RRF_K + 1))
    assert fused_relevance(3, 5) == pytest.approx(both)
    # Appearing in both lists beats first place in only one.
    assert fused_relevance(10, 10) > fused_relevance(1, None)


def test_priors_are_bounded_so_relevance_still_decides() -> None:
    assert prior(1.0, 1.0) == pytest.approx(1.0)
    assert prior(0.0, 0.0) == pytest.approx(PRIOR_FLOOR * PRIOR_FLOOR)
    rows = [
        _row("in both lists, 90 days old", confidence=0.9, age_days=90, vector_rank=1, text_rank=1),
        _row("vector only, fresh, sure", confidence=1.0, age_days=0, vector_rank=2, text_rank=None),
        _row("text only, fresh, unsure", confidence=0.3, age_days=0, vector_rank=None, text_rank=2),
    ]
    ranked = rank_memories(rows, NOW, half_life_days=30)
    assert [m.content for m in ranked] == [
        "in both lists, 90 days old",
        "vector only, fresh, sure",
        "text only, fresh, unsure",
    ]
    top = ranked[0]
    assert top.relevance == pytest.approx(1.0)
    assert top.recency == pytest.approx(0.5**3)
    # similarity x confidence x recency would have kept only 0.125 of it for age alone.
    assert top.score == pytest.approx(prior(0.9, 0.5**3))


def test_negative_similarity_clamps_to_zero_and_score_comes_from_ranks() -> None:
    (only,) = rank_memories([_row("x", 1.0, 0, None, 1, similarity=-0.4)], NOW, 30)
    assert only.similarity == 0.0
    assert only.score == pytest.approx(0.5)


def test_tiktoken_counts_real_tokens_per_encoding() -> None:
    o200k = TiktokenCounter("o200k_base")
    assert o200k.count("hello world") == 2
    assert o200k.count("") == 0
    assert o200k.count("<|endoftext|>") > 1  # special tokens are counted as plain text
    assert TiktokenCounter("cl100k_base").encoding_name == "cl100k_base"


def test_packing_respects_token_budget_and_skips_oversized() -> None:
    counter = TiktokenCounter("o200k_base")
    texts = ["use uv run pytest", "word " * 200, "ruff format before commit"]
    costs = [counter.count(t) for t in texts]
    budget = 5 + costs[0] + costs[2]
    packed = pack_under_budget(texts, texts, budget=budget, counter=counter, reserved=5)
    assert packed.items == [texts[0], texts[2]]
    assert packed.tokens_used == budget
    assert packed.dropped == 1
