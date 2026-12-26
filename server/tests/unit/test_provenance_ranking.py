"""File-proximity boost and staleness demotion applied on top of fused relevance."""

import uuid
from datetime import UTC, datetime

import pytest

from somnia.retrieval.ranking import (
    MemoryCandidateRow,
    apply_provenance,
    file_proximity_boost,
    rank_memories,
)

STALE_AT = datetime(2026, 10, 1, tzinfo=UTC)


def _row(
    content: str,
    vector_rank: int | None,
    text_rank: int | None,
    file_paths: list[str] | None = None,
    stale: bool = False,
) -> MemoryCandidateRow:
    return MemoryCandidateRow(
        id=uuid.uuid4(),
        type="fact",
        scope="repo",
        content=content,
        confidence=0.8,
        similarity=0.5,
        vector_rank=vector_rank,
        text_rank=text_rank,
        file_paths=file_paths or [],
        stale_at=STALE_AT if stale else None,
        stale_reason="file modified since abc1234: src/a.py" if stale else None,
    )


def test_file_proximity_boost_prefers_exact_path_over_parent_directory() -> None:
    files = ["src/api/routes.py"]
    assert file_proximity_boost(["src/api/routes.py"], files) == pytest.approx(0.25)
    assert file_proximity_boost(["src/api/deps.py"], files) == pytest.approx(0.10)
    assert file_proximity_boost(["src/db/conn.py"], files) == 0.0
    assert file_proximity_boost([], files) == 0.0
    assert file_proximity_boost(["src/api/routes.py"], []) == 0.0


def test_exact_and_parent_matches_lift_anchored_memories() -> None:
    generic = _row("generic repo note", 1, 1)
    sibling = _row("sibling file note", 2, 2, ["src/api/deps.py"])
    exact = _row("exact file note", 3, 3, ["src/api/routes.py"])
    rows = [generic, sibling, exact]
    base = {m.content: m.score for m in rank_memories(rows)}
    boosted = apply_provenance(rank_memories(rows), rows, ["src/api/routes.py"])
    scores = {m.content: m.score for m in boosted}
    assert scores["generic repo note"] == pytest.approx(base["generic repo note"])
    assert scores["sibling file note"] == pytest.approx(base["sibling file note"] + 0.10)
    assert scores["exact file note"] == pytest.approx(base["exact file note"] + 0.25)
    assert next(m.content for m in boosted) == "exact file note"


def test_boost_is_capped_at_1_25_and_stale_scores_are_halved() -> None:
    top = _row("top", 1, 1, ["src/a.py"])
    stale = _row("stale", 1, 1, stale=True)
    rows = [top, stale]
    rescored = {m.content: m for m in apply_provenance(rank_memories(rows), rows, ["src/a.py"])}
    assert rescored["top"].score == pytest.approx(1.25)
    assert rescored["top"].stale is False
    assert rescored["stale"].score == pytest.approx(0.5)
    assert rescored["stale"].stale is True
    assert rescored["stale"].stale_reason == "file modified since abc1234: src/a.py"
