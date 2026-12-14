"""Hybrid retrieval: undreamt chunks are searchable immediately, weighted below memories,
deduped against memories, and marked with their source."""

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from somnia.config import DreamPolicy
from somnia.db.client import Conn
from somnia.ingestion.pipeline import process_pending_events
from somnia.memory.candidates import ChunkCandidateRow
from somnia.memory.dreaming import run_dream
from somnia.memory.hybrid import chunk_items, merge_ranked
from somnia.memory.ranking import RankedMemory, prior
from tests.conftest import FIXED_NOW, Device, post_session
from tests.fixtures.providers import FakeEmbedder, FakeLlm


def _memory(relevance: float, confidence: float) -> RankedMemory:
    return RankedMemory(
        id=uuid.uuid4(),
        type="fact",
        scope="repo",
        content="memory",
        confidence=confidence,
        similarity=0.8,
        relevance=relevance,
        recency=1.0,
        score=relevance * prior(confidence, 1.0),
    )


def _chunk(overlap: float, vector_rank: int | None = 1) -> ChunkCandidateRow:
    return ChunkCandidateRow(
        id=7,
        session_id=uuid.uuid4(),
        content="chunk",
        created_at=FIXED_NOW,
        similarity=0.8,
        vector_rank=vector_rank,
        text_rank=None,
        memory_overlap=overlap,
    )


def test_chunks_are_weighted_below_memories_and_deduped() -> None:
    (chunk,) = chunk_items([_chunk(0.1)], FIXED_NOW, 30, 0.5, 0.9)
    assert (chunk.source, chunk.id, chunk.confidence) == ("chunk", "chunk:7", 0.5)
    assert chunk.relevance == pytest.approx(0.5)
    assert chunk.score == pytest.approx(0.5 * prior(0.5, 1.0))
    # Equal relevance: a full-confidence memory outranks the chunk.
    ranked = merge_ranked([_memory(0.5, 1.0)], [chunk], k=5)
    assert [i.source for i in ranked] == ["memory", "chunk"]
    # A chunk that restates a candidate memory is dropped.
    assert chunk_items([_chunk(0.95)], FIXED_NOW, 30, 0.5, 0.9) == []
    assert merge_ranked([_memory(0.5, 1.0)], [chunk], k=1)[0].source == "memory"
    older = chunk_items([_chunk(0.0)], FIXED_NOW + timedelta(days=30), 30, 0.5, 0.9)
    assert older[0].score == pytest.approx(0.5 * prior(0.5, 0.5))  # recency decays chunks too


def test_near_duplicate_memories_take_one_slot() -> None:
    best, restated, other = _memory(1.0, 1.0), _memory(0.9, 1.0), _memory(0.4, 1.0)
    pair = (min(best.id, restated.id), max(best.id, restated.id))
    ranked = merge_ranked([best, restated, other], [], k=2, duplicate_pairs=frozenset({pair}))
    assert [i.id for i in ranked] == [str(best.id), str(other.id)]
    assert len(merge_ranked([best, restated, other], [], k=2)) == 2


def _context(client: TestClient, device: Device, query: str) -> list[dict[str, object]]:
    response = client.get(
        "/v1/context",
        headers=device.headers,
        params={"repo": "acme/api", "branch": "main", "query": query},
    )
    assert response.status_code == 200, response.text
    items = response.json()["memories"]
    assert isinstance(items, list)
    return items


@pytest.mark.db
def test_undreamt_chunks_are_searchable_until_dreamt(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    session_id = post_session(client, device, ["deploy with fly launch to staging"])
    assert _context(client, device, "deploy fly staging") == []  # not yet chunked
    while process_pending_events(service_conn, FakeEmbedder(), 100, 1200, 150):
        pass

    (item,) = _context(client, device, "deploy fly staging")
    assert item["source"] == "chunk"
    assert item["session_id"] == session_id
    assert item["type"] is None
    assert item["confidence"] == pytest.approx(0.5)
    assert "deploy with fly launch to staging" in str(item["content"])

    # Another user never sees these chunks (RLS).
    from tests.conftest import make_device

    other = make_device(service_conn, "user-b")
    other_view = client.get(
        "/v1/context",
        headers=other.headers,
        params={"repo": "acme/api", "branch": "main", "query": "deploy fly staging"},
    )
    assert other_view.json()["memories"] == []

    # Same content as a memory: the chunk is deduped and only the memory is returned.
    chunk_text = str(item["content"])
    service_conn.execute(
        "insert into public.memories (user_id, type, scope, repo, branch, content, embedding,"
        " confidence) values (%s, 'fact', 'branch', 'acme/api', 'main', %s, %s, 0.8)",
        (device.user_id, chunk_text, str(FakeEmbedder().embed([chunk_text])[0])),
    )
    assert [i["source"] for i in _context(client, device, "deploy fly staging")] == ["memory"]

    # Once dreamt, the session's chunks leave the hybrid pool.
    service_conn.execute("update public.memories set archived_at = now()")
    run_dream(service_conn, FakeLlm(), FakeEmbedder(), DreamPolicy(), FIXED_NOW)
    assert [i["source"] for i in _context(client, device, "deploy fly staging")] == []


@pytest.mark.db
def test_undreamt_chunks_stay_on_their_branch(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    session_id = post_session(client, device, ["topic-only migration notes"], branch="topic")
    assert process_pending_events(service_conn, FakeEmbedder(), 100, 1200, 150) == 1
    assert _context(client, device, "topic-only migration notes") == []
    response = client.get(
        "/v1/context",
        headers=device.headers,
        params={"repo": "acme/api", "branch": "topic", "query": "topic-only migration notes"},
    )
    assert response.status_code == 200, response.text
    assert [item["session_id"] for item in response.json()["memories"]] == [session_id]


@pytest.mark.db
def test_late_event_is_searchable_and_dreamed_once(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    session_id = post_session(client, device, ["start"])
    url = f"/v1/sessions/{session_id}/events"
    for seq, content in ((3, "work complete"), (2, "remember: amber migration ledger")):
        response = client.post(
            url,
            headers=device.headers,
            json={
                "events": [
                    {
                        "seq": seq,
                        "kind": "message",
                        "payload": {"role": "user", "content": content},
                    }
                ]
            },
        )
        assert response.status_code == 202, response.text
        assert process_pending_events(service_conn, FakeEmbedder(), 100, 1200, 150) > 0
        if seq == 2:
            (item,) = _context(client, device, "amber migration ledger")
            assert "amber migration ledger" in str(item["content"])
        run_dream(service_conn, FakeLlm(), FakeEmbedder(), DreamPolicy(), FIXED_NOW)
    run_dream(
        service_conn, FakeLlm(), FakeEmbedder(), DreamPolicy(), FIXED_NOW + timedelta(seconds=1)
    )
    assert service_conn.execute("select content from public.memories").fetchall() == [
        ("amber migration ledger",),
    ]
    assert service_conn.execute("select dreamed_through_seq from public.sessions").fetchone() == (
        3,
    )
    assert service_conn.execute("select count(*) from public.checkpoints").fetchone() == (2,)
