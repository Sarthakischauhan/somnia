import uuid

import pytest

from somnia.memories.tokenizer import TiktokenCounter
from somnia.retrieval.packing import pack_under_budget
from somnia.retrieval.ranking import (
    RRF_K,
    MemoryCandidateRow,
    fused_relevance,
    rank_memories,
)


def _row(
    content: str,
    confidence: float,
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
        vector_rank=vector_rank,
        text_rank=text_rank,
    )


def test_fused_relevance_is_normalised_reciprocal_rank_fusion() -> None:
    assert fused_relevance(1, 1) == pytest.approx(1.0)
    assert fused_relevance(1, None) == pytest.approx(0.5)
    assert fused_relevance(None, None) == 0.0
    both = (1 / (RRF_K + 3) + 1 / (RRF_K + 5)) / (2 / (RRF_K + 1))
    assert fused_relevance(3, 5) == pytest.approx(both)
    # Appearing in both lists beats first place in only one.
    assert fused_relevance(10, 10) > fused_relevance(1, None)


def test_rank_decides_and_confidence_only_breaks_ties() -> None:
    rows = [
        _row("rank 3, sure", confidence=1.0, vector_rank=3, text_rank=None),
        _row("rank 1, unsure", confidence=0.1, vector_rank=1, text_rank=None),
        _row("text rank 1, sure", confidence=0.9, vector_rank=None, text_rank=1),
        _row("both lists, unsure", confidence=0.1, vector_rank=2, text_rank=2),
    ]
    ranked = rank_memories(rows)
    assert [m.content for m in ranked] == [
        "both lists, unsure",
        "text rank 1, sure",  # ties "rank 1, unsure" on score and wins on confidence
        "rank 1, unsure",
        "rank 3, sure",
    ]
    assert ranked[0].score == pytest.approx(fused_relevance(2, 2))


def test_negative_similarity_clamps_to_zero_and_score_comes_from_ranks() -> None:
    (only,) = rank_memories([_row("x", 1.0, None, 1, similarity=-0.4)])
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
