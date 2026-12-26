"""Pinned memories survive dreaming (no silent supersede, merge-away or decay), and expired
or long-stale unpinned memories are archived by dreaming without being deleted."""

from datetime import timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from somnia.config import DreamPolicy
from somnia.db.client import Conn
from somnia.db.vectors import to_vector_literal
from somnia.dream.apply import apply_review
from somnia.dream.plan import MergeAction, SupersedeAction
from somnia.dream.review import Review
from somnia.memory.dreaming import run_dream
from somnia.memory.run_log import DreamCounts
from tests.conftest import FIXED_NOW, Device
from tests.fixtures.providers import FakeEmbedder, FakeLlm

pytestmark = pytest.mark.db

POLICY = DreamPolicy(similarity_threshold=0.5)


def _memory(
    conn: Conn,
    device: Device,
    content: str,
    *,
    pinned: bool = False,
    valid_until_days: float | None = None,
    stale_days_ago: float | None = None,
    age_days: float = 0,
) -> UUID:
    row = conn.execute(
        "insert into public.memories (user_id, type, scope, repo, content, embedding, confidence,"
        " pinned, valid_from, valid_until, stale_at, created_at) values (%s, 'fact', 'repo',"
        " 'acme/api', %s, %s::extensions.vector, 0.8, %s, %s, %s, %s, %s) returning id",
        (
            device.user_id,
            content,
            to_vector_literal(FakeEmbedder().embed([content])[0]),
            pinned,
            FIXED_NOW - timedelta(days=age_days + 60),
            None if valid_until_days is None else FIXED_NOW + timedelta(days=valid_until_days),
            None if stale_days_ago is None else FIXED_NOW - timedelta(days=stale_days_ago),
            FIXED_NOW - timedelta(days=age_days),
        ),
    ).fetchone()
    assert row is not None
    return UUID(str(row[0]))


def _state(conn: Conn, memory_id: UUID) -> tuple[str, bool, bool, float]:
    row = conn.execute(
        "select content, superseded_by is not null, archived_at is not null, confidence"
        " from public.memories where id = %s",
        (memory_id,),
    ).fetchone()
    assert row is not None
    return str(row[0]), bool(row[1]), bool(row[2]), float(row[3])


def _session(client: TestClient, device: Device, message: str) -> None:
    session = client.post(
        "/v1/sessions", headers=device.headers, json={"repo": "acme/api", "branch": "main"}
    ).json()
    posted = client.post(
        f"/v1/sessions/{session['id']}/events",
        headers=device.headers,
        json={
            "events": [
                {"seq": 1, "kind": "message", "payload": {"role": "user", "content": message}}
            ]
        },
    )
    assert posted.status_code == 202, posted.text


def _apply(conn: Conn, device: Device, action: MergeAction | SupersedeAction) -> list[str]:
    rejected, _ = apply_review(
        conn,
        device.user_id,
        Review(actions=[(0, action)]),
        [],
        FakeEmbedder(),
        FIXED_NOW,
        DreamCounts(),
        0.1,
    )
    return [r.reason for r in rejected]


def test_pipeline_flags_instead_of_superseding_or_merging_a_pinned_memory(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    pinned = _memory(service_conn, device, "tests run with pytest", pinned=True)
    _session(client, device, "remember: tests run with pytest locally")
    run_dream(service_conn, FakeLlm(), FakeEmbedder(), POLICY, FIXED_NOW)
    content, superseded, archived, _ = _state(service_conn, pinned)
    assert content == "tests run with pytest"
    assert not superseded
    assert not archived
    outcomes = [
        r[0] for r in service_conn.execute("select outcome from public.memory_conflicts").fetchall()
    ]
    assert outcomes == ["flagged"]

    other = _memory(service_conn, device, "deploys use fly.io", pinned=True)
    _session(client, device, "remember: deploys do not use fly.io")
    run_dream(service_conn, FakeLlm(), FakeEmbedder(), POLICY, FIXED_NOW + timedelta(days=1))
    _, superseded, _, _ = _state(service_conn, other)
    assert not superseded
    flagged = service_conn.execute(
        "select count(*) from public.memory_conflicts where outcome = 'flagged'"
        " and existing_memory_id = %s",
        (other,),
    ).fetchone()
    assert flagged is not None
    assert flagged[0] == 1


def test_agent_apply_does_not_supersede_or_merge_away_pinned_memories(
    device: Device, service_conn: Conn
) -> None:
    pinned = _memory(service_conn, device, "pinned rule", pinned=True)
    replacement = _memory(service_conn, device, "replacement rule")
    _apply(
        service_conn,
        device,
        SupersedeAction(kind="supersede", old_id=str(pinned), new_id=str(replacement)),
    )
    _, superseded, archived, _ = _state(service_conn, pinned)
    assert not superseded
    assert not archived
    flagged = service_conn.execute(
        "select outcome, status from public.memory_conflicts where existing_memory_id = %s",
        (pinned,),
    ).fetchall()
    assert [tuple(r) for r in flagged] == [("flagged", "open")]

    keeper = _memory(service_conn, device, "keeper")
    reasons = _apply(
        service_conn,
        device,
        MergeAction(kind="merge", keep_id=str(keeper), merge_ids=[str(pinned)]),
    )
    assert reasons == ["a pinned memory is not merged away"]
    assert _state(service_conn, pinned)[2] is False


def test_pinned_memory_is_not_decayed(device: Device, service_conn: Conn) -> None:
    pinned = _memory(service_conn, device, "pinned idle", pinned=True, age_days=90)
    idle = _memory(service_conn, device, "unpinned idle", age_days=90)
    run_dream(service_conn, FakeLlm(), FakeEmbedder(), POLICY, FIXED_NOW)
    assert _state(service_conn, pinned)[3] == pytest.approx(0.8)
    assert _state(service_conn, idle)[3] < 0.8


def test_expired_and_long_stale_unpinned_memories_are_archived(
    device: Device, service_conn: Conn
) -> None:
    expired = _memory(service_conn, device, "expired", valid_until_days=-1)
    pinned_expired = _memory(
        service_conn, device, "pinned expired", pinned=True, valid_until_days=-1
    )
    long_stale = _memory(service_conn, device, "long stale", stale_days_ago=31)
    recent_stale = _memory(service_conn, device, "recent stale", stale_days_ago=5)
    pinned_stale = _memory(service_conn, device, "pinned stale", pinned=True, stale_days_ago=90)
    run_dream(service_conn, FakeLlm(), FakeEmbedder(), POLICY, FIXED_NOW)
    assert _state(service_conn, expired)[2] is True
    assert _state(service_conn, long_stale)[2] is True
    assert _state(service_conn, pinned_expired)[2] is False
    assert _state(service_conn, recent_stale)[2] is False
    assert _state(service_conn, pinned_stale)[2] is False
    total = service_conn.execute("select count(*) from public.memories").fetchone()
    assert total is not None
    assert total[0] == 5
