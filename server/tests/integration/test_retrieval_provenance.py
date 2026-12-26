"""GET /v1/context: ?files= proximity boost, stale demotion, 1-hop coexist expansion and
dispute transparency."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from somnia.db.client import Conn
from somnia.db.vectors import to_vector_literal
from tests.conftest import FIXED_NOW, Device
from tests.fixtures.providers import FakeEmbedder

pytestmark = pytest.mark.db


def _memory(
    conn: Conn,
    device: Device,
    content: str,
    *,
    file_paths: list[str] | None = None,
    stale_reason: str | None = None,
    age_days: float = 0,
) -> str:
    row = conn.execute(
        "insert into public.memories (user_id, type, scope, repo, content, embedding, confidence,"
        " valid_from, created_at, file_paths, stale_at, stale_reason)"
        " values (%s, 'fact', 'repo', 'acme/api', %s, %s::extensions.vector, 0.8, %s, %s, %s,"
        " %s, %s) returning id",
        (
            device.user_id,
            content,
            to_vector_literal(FakeEmbedder().embed([content])[0]),
            FIXED_NOW - timedelta(days=age_days + 30),
            FIXED_NOW - timedelta(days=age_days),
            file_paths or [],
            FIXED_NOW if stale_reason else None,
            stale_reason,
        ),
    ).fetchone()
    assert row is not None
    return str(row[0])


def _link(conn: Conn, device: Device, a: str, b: str, outcome: str) -> None:
    status = "open" if outcome == "flagged" else "resolved"
    conn.execute(
        "insert into public.memory_conflicts (user_id, repo, existing_memory_id,"
        " candidate_memory_id, outcome, status) values (%s, 'acme/api', %s, %s, %s, %s)",
        (device.user_id, a, b, outcome, status),
    )


def _context(
    client: TestClient,
    device: Device,
    query: str | None,
    files: list[str] | None = None,
    budget: int | None = None,
    k: int = 10,
) -> dict[str, object]:
    params: list[tuple[str, str | int]] = [("repo", "acme/api"), ("branch", "main"), ("k", k)]
    if query is not None:
        params.append(("query", query))
    params.extend(("files", f) for f in files or [])
    if budget is not None:
        params.append(("token_budget", budget))
    response = client.get("/v1/context", headers=device.headers, params=params)
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


def _items(body: dict[str, object]) -> list[dict[str, object]]:
    items = body["memories"]
    assert isinstance(items, list)
    return items


def test_files_boost_exact_path_then_parent_directory(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _memory(service_conn, device, "deploys use fly")
    _memory(service_conn, device, "deploys use fly machines", file_paths=["src/deploy/fly.py"])
    _memory(service_conn, device, "deploys use fly regions", file_paths=["src/deploy/regions.py"])
    boosted = _items(_context(client, device, "deploys use fly", files=["./src/deploy/fly.py"]))
    by_content = {i["content"]: i for i in boosted}
    exact = by_content["deploys use fly machines"]["score"]
    sibling = by_content["deploys use fly regions"]["score"]
    generic = by_content["deploys use fly"]["score"]
    assert isinstance(exact, float)
    assert isinstance(sibling, float)
    assert isinstance(generic, float)
    base = {i["content"]: i["score"] for i in _items(_context(client, device, "deploys use fly"))}
    assert exact == pytest.approx(float(str(base["deploys use fly machines"])) + 0.25)
    assert sibling == pytest.approx(float(str(base["deploys use fly regions"])) + 0.10)
    assert generic == pytest.approx(float(str(base["deploys use fly"])))


def test_files_are_capped_at_25_paths(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _memory(service_conn, device, "deploys use fly", file_paths=["src/late.py"])
    files = [f"other/f{n}.py" for n in range(25)] + ["src/late.py"]
    (item,) = _items(_context(client, device, "deploys use fly", files=files))
    (alone,) = _items(_context(client, device, "deploys use fly"))
    assert item["score"] == alone["score"]


def test_stale_memory_is_demoted_and_reports_its_reason(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _memory(service_conn, device, "deploys use fly", stale_reason="file deleted: deploy.sh")
    (fresh,) = _items(_context(client, device, "deploys use fly"))
    service_conn.execute("update public.memories set stale_at = null, stale_reason = null")
    (before,) = _items(_context(client, device, "deploys use fly"))
    assert fresh["stale"] is True
    assert fresh["stale_reason"] == "file deleted: deploy.sh"
    assert before["stale"] is False
    assert before["stale_reason"] is None
    assert fresh["score"] == pytest.approx(float(str(before["score"])) * 0.5)


def test_coexist_neighbor_is_packed_after_primary_memories(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    primary = _memory(service_conn, device, "deploys use fly")
    neighbor = _memory(service_conn, device, "staging database resets nightly")
    _link(service_conn, device, primary, neighbor, "coexist")
    items = _items(_context(client, device, "deploys use fly", k=1))
    sources = {i["content"]: i["source"] for i in items}
    assert sources["deploys use fly"] == "memory"
    assert sources.get("staging database resets nightly") == "linked_memory"
    assert [i["source"] for i in items][-1] == "linked_memory"


def test_coexist_neighbor_is_dropped_when_budget_is_exhausted(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    primary = _memory(service_conn, device, "deploys use fly")
    neighbor = _memory(service_conn, device, "staging database resets nightly")
    _link(service_conn, device, primary, neighbor, "coexist")
    full = _context(client, device, "deploys use fly", k=1)
    used = full["tokens_used"]
    assert isinstance(used, int)
    tight = _items(_context(client, device, "deploys use fly", k=1, budget=used - 1))
    # One token short of the full packing, so the linked neighbour no longer fits.
    contents = [i["content"] for i in tight]
    assert "deploys use fly" in contents
    assert "staging database resets nightly" not in contents


def test_disputed_memory_carries_withheld_content(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    older = _memory(service_conn, device, "deploys use fly.io", age_days=5)
    newer_text = "deploys do not use fly.io"
    newer = _memory(service_conn, device, newer_text)
    _link(service_conn, device, older, newer, "flagged")
    service_conn.execute("update public.project_profile_entries set retired_at = %s", (FIXED_NOW,))
    items = _items(_context(client, device, "deploys"))
    contents = [i["content"] for i in items]
    assert "deploys use fly.io" not in contents
    (served,) = [i for i in items if i["content"] == newer_text]
    assert served["disputed"] is True
    assert served["disputed_against"] == "deploys use fly.io"
