"""Integration tests for retrieval cues, negative applicability rules, branch scoping,
and test-failure fallback recall on real Postgres 17 + pgvector."""

from typing import cast

import pytest
from fastapi.testclient import TestClient

from somnia.config import DreamPolicy
from somnia.database import Conn
from somnia.dream.dreaming import run_dream
from somnia.memories.models import MemoryCandidate, SessionDigest
from tests.conftest import FIXED_NOW, Device
from tests.fixtures.providers import FakeEmbedder, FakeLlm

pytestmark = pytest.mark.db

SECRET = "sk-cccccccccccccccccccccccccccccc"


def _post_memory(client: TestClient, device: Device, **body: object) -> dict[str, object]:
    payload: dict[str, object] = {"repo": "acme/api", "scope": "repo", "type": "fact"}
    payload.update(body)
    response = client.post("/v1/memories", headers=device.headers, json=payload)
    assert response.status_code in (200, 201), response.text
    return cast(dict[str, object], response.json())


def test_cues_avoid_when_and_on_failure_only_crud_dedupe_and_redaction(
    client: TestClient, device: Device
) -> None:
    created = _post_memory(
        client,
        device,
        type="procedure",
        content="Run uv sync --locked to rebuild the local venv.",
        cues=["pytest import error", f"secret {SECRET}"],
        avoid_when=["inside docker container"],
        on_failure_only=True,
    )
    assert created["cues"] == ["pytest import error", "secret [REDACTED:api_key]"]
    assert created["avoid_when"] == ["inside docker container"]
    assert created["on_failure_only"] is True

    deduped = _post_memory(
        client,
        device,
        type="procedure",
        content="  run uv sync --locked to rebuild the local venv. ",
        cues=["ModuleNotFoundError"],
        avoid_when=["production deploy"],
    )
    assert deduped["id"] == created["id"]
    assert deduped["cues"] == [
        "pytest import error",
        "secret [REDACTED:api_key]",
        "ModuleNotFoundError",
    ]
    assert deduped["avoid_when"] == ["inside docker container", "production deploy"]
    assert deduped["on_failure_only"] is True

    patched = client.patch(
        f"/v1/memories/{created['id']}",
        headers=device.headers,
        json={"cues": ["venv mismatch"], "on_failure_only": False},
    )
    assert patched.status_code == 200, patched.text
    patched_body = patched.json()
    assert patched_body["cues"] == ["venv mismatch"]
    assert patched_body["on_failure_only"] is False

    detail = client.get(f"/v1/memories/{created['id']}", headers=device.headers)
    assert detail.status_code == 200
    assert detail.json()["memory"]["cues"] == ["venv mismatch"]


def test_cues_lift_phrasing_mismatch_and_avoid_when_suppresses_false_positives(
    client: TestClient, device: Device
) -> None:
    target = _post_memory(
        client,
        device,
        type="procedure",
        content="Set PGPOOL_MAX=10 in deploy.toml.",
        cues=["connection exhaustion during staging load spike"],
    )
    suppressed = _post_memory(
        client,
        device,
        type="procedure",
        content="Restart the connection pool during staging load spike by flushing pgbouncer.",
        avoid_when=["running local unit tests"],
    )

    resp = client.get(
        "/v1/context",
        headers=device.headers,
        params={
            "repo": "acme/api",
            "branch": "main",
            "query": "connection exhaustion during staging load spike",
        },
    )
    assert resp.status_code == 200, resp.text
    ids = [m["id"] for m in resp.json()["memories"]]
    assert target["id"] in ids
    assert ids[0] == target["id"]
    assert suppressed["id"] in ids

    suppressed_resp = client.get(
        "/v1/context",
        headers=device.headers,
        params={
            "repo": "acme/api",
            "branch": "main",
            "query": "connection pool failure while running local unit tests",
        },
    )
    assert suppressed_resp.status_code == 200
    suppressed_ids = [m["id"] for m in suppressed_resp.json()["memories"]]
    assert suppressed["id"] not in suppressed_ids


def test_git_branch_scoping_boosts_active_keeps_default_and_isolates_other_features(
    client: TestClient, device: Device
) -> None:
    default_mem = _post_memory(
        client,
        device,
        scope="branch",
        branch="main",
        content="Checkout flow uses idempotency keys on retries.",
    )
    repo_mem = _post_memory(
        client,
        device,
        scope="repo",
        content="Checkout flow validates billing postal codes.",
    )
    active_mem = _post_memory(
        client,
        device,
        scope="branch",
        branch="feat/checkout-v2",
        content="Checkout flow uses v2 ledger table on this branch.",
    )
    other_mem = _post_memory(
        client,
        device,
        scope="branch",
        branch="feat/legacy-billing",
        content="Checkout flow uses deprecated v1 ledger table.",
    )

    resp = client.get(
        "/v1/context",
        headers=device.headers,
        params={
            "repo": "acme/api",
            "branch": "feat/checkout-v2",
            "query": "checkout flow ledger",
        },
    )
    assert resp.status_code == 200, resp.text
    ids = [m["id"] for m in resp.json()["memories"]]
    assert active_mem["id"] in ids
    assert default_mem["id"] in ids
    assert repo_mem["id"] in ids
    assert other_mem["id"] not in ids
    assert ids[0] == active_mem["id"]


def test_default_recall_skips_on_failure_only_while_fallback_returns_top_repair(
    client: TestClient, device: Device
) -> None:
    repair = _post_memory(
        client,
        device,
        type="procedure",
        content=(
            "Fix pgvector UndefinedObject by running"
            " CREATE EXTENSION vector WITH SCHEMA extensions."
        ),
        cues=["type vector does not exist", "pgvector UndefinedObject"],
        on_failure_only=True,
    )
    fault_only = _post_memory(
        client,
        device,
        type="procedure",
        content="pgvector UndefinedObject happened on CI yesterday.",
        cues=["type vector does not exist"],
        on_failure_only=True,
    )
    stale_repair = _post_memory(
        client,
        device,
        type="procedure",
        content="Fix pgvector UndefinedObject by installing pgvector 0.4 manually.",
        cues=["type vector does not exist"],
        on_failure_only=True,
        file_paths=["supabase/migrations/001.sql"],
    )
    stale_resp = client.post(
        "/v1/memories/staleness",
        headers=device.headers,
        json={
            "repo": "acme/api",
            "checks": [
                {
                    "memory_id": stale_repair["id"],
                    "status": "stale",
                    "reason": "migration superseded",
                }
            ],
        },
    )
    assert stale_resp.status_code == 200

    proactive = client.get(
        "/v1/context",
        headers=device.headers,
        params={
            "repo": "acme/api",
            "branch": "main",
            "query": "pgvector UndefinedObject type vector does not exist",
        },
    )
    assert proactive.status_code == 200
    proactive_ids = [m["id"] for m in proactive.json()["memories"]]
    assert repair["id"] not in proactive_ids
    assert fault_only["id"] not in proactive_ids

    fallback = client.post(
        "/v1/memories/fallback",
        headers=device.headers,
        json={
            "repo": "acme/api",
            "branch": "main",
            "error": "psycopg.errors.UndefinedObject: type vector does not exist",
            "limit": 1,
        },
    )
    assert fallback.status_code == 200, fallback.text
    items = fallback.json()["memories"]
    assert len(items) == 1
    assert items[0]["id"] == repair["id"]
    assert items[0]["on_failure_only"] is True
    assert items[0]["cues"] == ["type vector does not exist", "pgvector UndefinedObject"]

    miss = client.post(
        "/v1/memories/fallback",
        headers=device.headers,
        json={
            "repo": "acme/api",
            "branch": "main",
            "error": "unrelated frontend css flexbox overflow",
            "min_score": 0.9,
        },
    )
    assert miss.status_code == 200
    assert miss.json()["memories"] == []


def test_dream_consolidation_stores_and_merges_cues_avoid_when_and_on_failure_only(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    session = client.post(
        "/v1/sessions",
        headers=device.headers,
        json={"repo": "acme/api", "branch": "main"},
    ).json()
    client.post(
        f"/v1/sessions/{session['id']}/events",
        headers=device.headers,
        json={
            "events": [
                {
                    "seq": 1,
                    "kind": "message",
                    "payload": {"role": "user", "content": "Fixed flaky test by resetting pool"},
                }
            ]
        },
    )

    class _CueLlm(FakeLlm):
        def summarize_session(self, transcript: str) -> SessionDigest:
            return SessionDigest(
                goal="Fix flaky DB test",
                state="Done",
                memories=[
                    MemoryCandidate(
                        type="procedure",
                        scope="repo",
                        content=(
                            "Reset psycopg pool between integration tests to fix pool exhaustion."
                        ),
                        confidence=0.9,
                        cues=["PoolTimeout in pytest"],
                        avoid_when=["unit tests without postgres"],
                        on_failure_only=True,
                    )
                ],
            )

    run_dream(service_conn, _CueLlm(), FakeEmbedder(), DreamPolicy(), FIXED_NOW)
    row = service_conn.execute(
        "select cues, avoid_when, on_failure_only from public.memories where repo = 'acme/api'"
    ).fetchone()
    assert row is not None
    assert row[0] == ["PoolTimeout in pytest"]
    assert row[1] == ["unit tests without postgres"]
    assert row[2] is True
