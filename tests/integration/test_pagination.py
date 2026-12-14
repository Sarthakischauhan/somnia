"""Server-side pagination of the dashboard lists: limits, stable pages and total counts."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from somnia.config import DreamPolicy
from somnia.db.client import MAX_OFFSET, Conn
from somnia.db.vectors import to_vector_literal
from somnia.memory.dreaming import run_dream
from tests.conftest import FIXED_NOW, Device, make_device, post_session
from tests.fixtures.providers import FakeEmbedder, FakeLlm

pytestmark = pytest.mark.db

N = 7


def _memory(conn: Conn, device: Device, content: str) -> str:
    vector = to_vector_literal(FakeEmbedder().embed([content])[0])
    row = conn.execute(
        "insert into public.memories (user_id, type, scope, repo, branch, content, embedding)"
        " values (%s, 'fact', 'repo', 'acme/api', 'main', %s, %s::extensions.vector)"
        " returning id::text",
        (device.user_id, content, vector),
    ).fetchone()
    assert row is not None
    return str(row[0])


def _seed(conn: Conn, device: Device) -> None:
    """N rows in every paged list. Timestamps tie on purpose, so only the id tie-break keeps
    pages stable."""
    memories = [_memory(conn, device, f"fact number {i}") for i in range(N + 1)]
    for i in range(N):
        conn.execute(
            "insert into public.memory_conflicts (user_id, repo, existing_memory_id,"
            " candidate_memory_id, outcome, status, created_at) values (%s, 'acme/api', %s, %s,"
            " 'flagged', 'open', '2026-12-01')",
            (device.user_id, memories[i], memories[i + 1]),
        )
        conn.execute(
            "insert into public.dream_runs (user_id, trigger, status, requested_at)"
            " values (%s, 'manual', 'succeeded', '2026-12-01')",
            (device.user_id,),
        )
        conn.execute(
            "insert into public.tasks (user_id, created_by_device, title, updated_at)"
            " values (%s, %s, %s, '2026-12-01')",
            (device.user_id, device.device_id, f"task {i}"),
        )
        conn.execute(
            "insert into public.checkpoints (user_id, repo, branch, goal, state, source)"
            " values (%s, %s, 'main', 'goal', 'state', 'agent')",
            (device.user_id, f"acme/repo{i}"),
        )
        make_device(conn, f"extra-{i}")  # another user's device: must not count
    for i in range(N - 1):
        conn.execute(
            "insert into public.devices (user_id, name, token_hash) values (%s, %s, %s)",
            (device.user_id, f"device {i}", f"hash-{i}"),
        )


LISTS: list[tuple[str, dict[str, Any], str]] = [
    ("/v1/memories", {}, "id"),
    ("/v1/conflicts", {"outcome": ["flagged"]}, "conflict"),
    ("/v1/checkpoints/latest", {}, "id"),
    ("/v1/tasks", {}, "id"),
    ("/v1/dream-runs", {}, "id"),
    ("/v1/devices", {}, "id"),
]


def _id(item: dict[str, Any], key: str) -> str:
    return str(item["conflict"]["id"] if key == "conflict" else item[key])


def _page(
    client: TestClient, device: Device, path: str, params: dict[str, Any], **paging: int
) -> dict[str, Any]:
    response = client.get(path, headers=device.headers, params={**params, **paging})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


@pytest.mark.parametrize(("path", "params", "key"), LISTS)
def test_pages_are_limited_stable_and_report_the_total(
    client: TestClient,
    device: Device,
    service_conn: Conn,
    path: str,
    params: dict[str, Any],
    key: str,
) -> None:
    _seed(service_conn, device)
    everything = _page(client, device, path, params, limit=100)
    total = everything["total"]
    ids = [_id(item, key) for item in everything["items"]]
    assert len(ids) == total >= N - 1

    walked: list[str] = []
    for offset in range(0, total, 3):
        page = _page(client, device, path, params, limit=3, offset=offset)
        assert page["total"] == total
        assert len(page["items"]) == min(3, total - offset)
        walked += [_id(item, key) for item in page["items"]]
    assert walked == ids  # no row repeated or skipped across pages
    assert (
        _page(client, device, path, params, limit=3, offset=0)["items"]
        == _page(client, device, path, params, limit=3, offset=0)["items"]
    )
    assert _page(client, device, path, params, limit=3, offset=total)["items"] == []


@pytest.mark.parametrize(("path", "params", "key"), LISTS)
def test_page_limits_are_validated(
    client: TestClient, device: Device, path: str, params: dict[str, Any], key: str
) -> None:
    for bad in ({"limit": 0}, {"limit": 201}, {"offset": -1}):
        assert client.get(path, headers=device.headers, params={**params, **bad}).status_code == 422


@pytest.mark.parametrize(
    ("path", "params"),
    [*((path, params) for path, params, _ in LISTS), ("/v1/project-learnings", {})],
)
def test_offsets_past_int4_are_refused_not_a_500(
    client: TestClient, device: Device, path: str, params: dict[str, Any]
) -> None:
    def status(offset: int) -> int:
        response = client.get(path, headers=device.headers, params={**params, "offset": offset})
        return int(response.status_code)

    assert status(MAX_OFFSET) == 200
    assert status(MAX_OFFSET + 1) == 422
    assert status(2**63) == 422  # used to reach Postgres and fail with a 500


def test_totals_and_pages_respect_filters(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _seed(service_conn, device)
    hits = _page(client, device, "/v1/memories", {"q": "number 3"}, limit=2)
    assert hits["total"] == 1  # the total follows the filter, not the page
    assert len(hits["items"]) == 1
    done = _page(client, device, "/v1/tasks", {"status": ["done"]}, limit=2)
    assert done["total"] == 0
    stranger = make_device(service_conn, "stranger")
    assert _page(client, stranger, "/v1/conflicts", {}, limit=2)["total"] == 0


@pytest.mark.usefixtures("profile")
def test_learnings_pages_are_stable_and_report_the_total(
    client: TestClient, device: Device
) -> None:
    path, params, key = "/v1/project-learnings", {"include_retired": True}, "id"
    everything = _page(client, device, path, params, limit=100)
    total = everything["total"]
    ids = [_id(item, key) for item in everything["items"]]
    assert len(ids) == total >= 4
    walked: list[str] = []
    for offset in range(0, total, 2):
        page = _page(client, device, path, params, limit=2, offset=offset)
        assert page["total"] == total
        walked += [_id(item, key) for item in page["items"]]
    assert walked == ids
    web = _page(client, device, path, {"repo": "acme/web"}, limit=1)
    assert web["total"] == 2


@pytest.fixture
def profile(client: TestClient, device: Device, service_conn: Conn) -> None:
    post_session(
        client,
        device,
        [
            "convention: every module is mypy strict",
            "decision: device tokens are stored hashed",
            "decision: device tokens are stored hashed with sha256",
            "next: add the project page",
        ],
    )
    post_session(client, device, ["gotcha: vitest needs jsdom"], repo="acme/web")
    run_dream(service_conn, FakeLlm(), FakeEmbedder(), DreamPolicy(), FIXED_NOW)
