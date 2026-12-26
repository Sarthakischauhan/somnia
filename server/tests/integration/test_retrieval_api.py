"""Session-start context ranking (vector + full-text fusion) and token budget against
real pgvector."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from somnia.database import Conn
from somnia.memories.tokenizer import TiktokenCounter
from somnia.retrieval.service import checkpoint_text
from somnia.sessions.models import CheckpointRecord
from somnia.vectors import to_vector_literal
from tests.conftest import FIXED_NOW, Device
from tests.fixtures.providers import FakeEmbedder

pytestmark = pytest.mark.db


def _memory(
    conn: Conn,
    device: Device,
    content: str,
    confidence: float,
    age_days: float,
    repo: str = "acme/api",
    superseded: bool = False,
) -> uuid.UUID:
    vector = to_vector_literal(FakeEmbedder().embed([content])[0])
    created = FIXED_NOW - timedelta(days=age_days)
    row = conn.execute(
        "insert into public.memories (user_id, type, scope, repo, content, embedding,"
        " confidence, created_at) values (%s, 'fact', 'repo', %s, %s, %s::extensions.vector,"
        " %s, %s) returning id",
        (device.user_id, repo, content, vector, confidence, created),
    ).fetchone()
    assert row is not None
    if superseded:
        conn.execute("update public.memories set superseded_by = id where id = %s", (row[0],))
    return uuid.UUID(str(row[0]))


def _vector(content: str) -> str:
    return to_vector_literal(FakeEmbedder().embed([content])[0])


def _context(client: TestClient, device: Device, query: str, k: int) -> list[dict[str, Any]]:
    response = client.get(
        "/v1/context",
        headers=device.headers,
        params={"repo": "acme/api", "branch": "main", "query": query, "k": k},
    )
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["memories"]
    return items


def test_context_fuses_vector_and_text_ranks_by_relevance_alone(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _memory(service_conn, device, "database migrations use supabase cli", 0.9, 0)
    # Close to the memory above but distinct: dreaming's reconciler kept both, so both are served.
    _memory(service_conn, device, "database migrations use supabase cli locally", 0.9, 120)
    _memory(service_conn, device, "database migrations use supabase", 0.2, 0)
    _memory(service_conn, device, "frontend uses tailwind", 0.9, 0)  # no shared term
    _memory(service_conn, device, "database migrations use supabase cli", 0.9, 0, repo="other/repo")
    _memory(
        service_conn, device, "database migrations use supabase cli old", 1.0, 0, superseded=True
    )

    items = _context(client, device, "database migrations supabase cli", k=5)
    assert {m["content"] for m in items} == {
        "database migrations use supabase cli",
        "database migrations use supabase cli locally",
        "database migrations use supabase",
    }
    scores = [m["score"] for m in items]
    assert scores == sorted(scores, reverse=True)
    assert all(0.0 < score <= 1.0 for score in scores)
    assert not {"recency", "relevance"} & items[0].keys()

    used = service_conn.execute(
        "select count(*) from public.memories where last_used_at is not null"
    ).fetchone()
    assert used is not None
    assert used[0] == 3


def test_an_old_confident_match_is_not_buried_by_fresh_weak_ones(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    """Age and confidence do not scale the score: the best match stays first."""
    _memory(service_conn, device, "hotfix branches start from the release tag", 0.3, 400)
    for i in range(12):
        _memory(service_conn, device, f"hotfix lunch note {i}", 1.0, 0)
    first = _context(client, device, "hotfix branches start from the release tag", k=5)[0]
    assert first["content"] == "hotfix branches start from the release tag"


def test_full_text_finds_stemmed_terms_the_vector_misses(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _memory(service_conn, device, "Migrations are applied in order", 0.6, 90)
    _memory(service_conn, device, "Format code with ruff before you push", 0.9, 0)

    (found,) = _context(client, device, "apply migration", k=5)
    assert found["content"] == "Migrations are applied in order"
    assert found["similarity"] == 0.0  # no shared token for the hashed bag-of-words vector
    assert found["score"] == pytest.approx(0.5)  # first place in the full-text list only
    assert _context(client, device, "the and of", k=5) == []  # stopwords match nothing


def test_global_memories_join_repo_scope_and_other_branches_stay_out(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    for scope, repo, branch, content in (
        ("global", "other/repo", None, "never force push shared branches"),
        ("branch", "acme/api", "topic", "force push is fine on topic"),
        ("branch", "acme/api", "main", "never force push main"),
    ):
        service_conn.execute(
            "insert into public.memories (user_id, type, scope, repo, branch, content, embedding,"
            " confidence) values (%s, 'convention', %s, %s, %s, %s, %s::extensions.vector, 0.8)",
            (device.user_id, scope, repo, branch, content, _vector(content)),
        )
    contents = {m["content"] for m in _context(client, device, "force push", k=5)}
    assert contents == {"never force push shared branches", "never force push main"}


def test_context_packs_checkpoint_and_memories_under_token_budget(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    session = client.post(
        "/v1/sessions", headers=device.headers, json={"repo": "acme/api", "branch": "main"}
    ).json()
    client.post(
        f"/v1/sessions/{session['id']}/checkpoints",
        headers=device.headers,
        json={"goal": "add retries", "state": "wip", "next_steps": ["write test"]},
    )
    # One-token filler words, so every note costs the same whichever two are ranked first.
    words = ["red", "blue", "green", "black", "white"]
    contents = [f"retries note {word} " + f"{word} " * 20 for word in words]
    for i, content in enumerate(contents):
        _memory(service_conn, device, content, 0.9, i)

    counter = TiktokenCounter("o200k_base")
    probe = client.get(
        "/v1/context",
        headers=device.headers,
        params={
            "repo": "acme/api",
            "branch": "main",
            "token_budget": 100_000,
            "k": 5,
        },
    ).json()
    checkpoint = CheckpointRecord.model_validate(probe["checkpoint"])
    checkpoint_tokens = counter.count(checkpoint_text(checkpoint))
    memory_tokens = [counter.count(m["content"]) for m in probe["memories"]]
    assert probe["tokens_used"] == checkpoint_tokens + sum(memory_tokens)
    assert probe["token_encoding"] == "o200k_base"

    budget = checkpoint_tokens + memory_tokens[0] + memory_tokens[1]
    body = client.get(
        "/v1/context",
        headers=device.headers,
        params={
            "repo": "acme/api",
            "branch": "main",
            "token_budget": budget,
            "k": 5,
        },
    ).json()
    assert body["checkpoint"]["goal"] == "add retries"
    assert body["tokens_used"] == budget
    assert len(body["memories"]) == 2
    assert body["dropped"] == 3


def test_handoff_returns_open_tasks_to_a_second_device(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    from somnia.auth.dependencies import generate_device_token, hash_device_token
    from tests.conftest import make_device, post_session

    session_id = post_session(client, device, ["continue the migration"])
    token = generate_device_token()
    service_conn.execute(
        "insert into public.devices (user_id, name, token_hash) values (%s, 'second', %s)",
        (device.user_id, hash_device_token(token)),
    )
    for body in (
        {"title": "Ship schema", "session_id": session_id},
        {"title": "Other branch", "repo": "acme/api", "branch": "other"},
    ):
        response = client.post("/v1/tasks", json=body, headers=device.headers)
        assert response.status_code == 201, response.text
    stranger = make_device(service_conn)
    params: dict[str, str | int] = {"repo": "acme/api", "branch": "main", "token_budget": 1}
    handoff = client.get("/v1/context", params=params, headers={"Authorization": f"Bearer {token}"})
    assert handoff.status_code == 200, handoff.text
    assert [task["title"] for task in handoff.json()["open_tasks"]] == ["Ship schema"]
    assert (
        client.get("/v1/context", params=params, headers=stranger.headers).json()["open_tasks"]
        == []
    )
