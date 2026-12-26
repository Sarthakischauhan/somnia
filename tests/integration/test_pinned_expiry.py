"""Expiry filtering in /v1/context, pinned exemption from decay, pinned packing priority."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from somnia.config import DreamPolicy
from somnia.db.client import Conn
from somnia.db.vectors import to_vector_literal
from somnia.memory.dreaming import run_dream
from tests.conftest import FIXED_NOW, Device
from tests.fixtures.providers import FakeEmbedder, FakeLlm

pytestmark = pytest.mark.db


def _memory(
    conn: Conn,
    device: Device,
    content: str,
    *,
    pinned: bool = False,
    valid_until_days: float | None = None,
    scope: str = "repo",
    age_days: float = 0,
) -> str:
    valid_until = None if valid_until_days is None else FIXED_NOW + timedelta(days=valid_until_days)
    row = conn.execute(
        "insert into public.memories (user_id, type, scope, repo, content, embedding, confidence,"
        " pinned, valid_from, valid_until, created_at) values (%s, 'fact', %s, %s, %s,"
        " %s::extensions.vector, 0.8, %s, %s, %s, %s) returning id",
        (
            device.user_id,
            scope,
            None if scope == "global" else "acme/api",
            content,
            to_vector_literal(FakeEmbedder().embed([content])[0]),
            pinned,
            FIXED_NOW - timedelta(days=age_days + 30),
            valid_until,
            FIXED_NOW - timedelta(days=age_days),
        ),
    ).fetchone()
    assert row is not None
    return str(row[0])


def _context(
    client: TestClient, device: Device, query: str | None, budget: int | None = None
) -> list[str]:
    params: dict[str, str | int] = {"repo": "acme/api", "branch": "main"}
    if query is not None:
        params["query"] = query
    if budget is not None:
        params["token_budget"] = budget
    response = client.get("/v1/context", headers=device.headers, params=params)
    assert response.status_code == 200, response.text
    return [m["content"] for m in response.json()["memories"]]


def test_expired_memory_is_excluded_but_not_deleted(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    expired = _memory(service_conn, device, "deploys use fly", valid_until_days=-1)
    _memory(service_conn, device, "deploys use fly machines", valid_until_days=5)
    contents = _context(client, device, "deploys fly")
    assert "deploys use fly" not in contents
    assert "deploys use fly machines" in contents
    row = service_conn.execute(
        "select archived_at, superseded_by from public.memories where id = %s", (expired,)
    ).fetchone()
    assert row == (None, None)


def test_pinned_memory_is_not_decayed(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    pinned = _memory(service_conn, device, "always run ruff", pinned=True, age_days=60)
    plain = _memory(service_conn, device, "sometimes run ruff", age_days=60)
    run_dream(
        service_conn,
        FakeLlm(),
        FakeEmbedder(),
        DreamPolicy(),
        FIXED_NOW,
    )
    rows: dict[str, float] = dict(
        service_conn.execute(
            "select id::text, confidence from public.memories where id in (%s, %s)",
            (pinned, plain),
        ).fetchall()
    )
    assert rows[pinned] == pytest.approx(0.8)
    assert rows[plain] < 0.8


def test_pinned_memories_come_before_ranked_ones_without_a_query(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _memory(service_conn, device, "frontend uses tailwind")
    _memory(service_conn, device, "database migrations use supabase cli")
    pinned = _memory(service_conn, device, "never commit secrets", pinned=True, scope="global")
    contents = _context(client, device, None)
    assert contents[0] == "never commit secrets"
    assert pinned


def test_pinned_memory_unrelated_to_the_query_is_not_forced_in(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _memory(service_conn, device, "database migrations use supabase cli")
    _memory(service_conn, device, "never commit secrets", pinned=True)
    contents = _context(client, device, "database migrations supabase cli")
    assert "never commit secrets" not in contents


def test_expired_pinned_memory_is_not_packed(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _memory(service_conn, device, "never commit secrets", pinned=True, valid_until_days=-2)
    assert "never commit secrets" not in _context(client, device, None)
