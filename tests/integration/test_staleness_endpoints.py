"""GET /v1/memories/anchored and POST /v1/memories/staleness, RLS-scoped."""

import pytest
from fastapi.testclient import TestClient

from somnia.db.client import Conn
from tests.conftest import Device, make_device

pytestmark = pytest.mark.db


def _post(client: TestClient, device: Device, content: str, **body: object) -> str:
    payload: dict[str, object] = {"content": content, "repo": "acme/api", **body}
    response = client.post("/v1/memories", headers=device.headers, json=payload)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _anchored(client: TestClient, device: Device) -> list[dict[str, object]]:
    response = client.get(
        "/v1/memories/anchored",
        headers=device.headers,
        params={"repo": "acme/api", "branch": "main"},
    )
    assert response.status_code == 200, response.text
    items: list[dict[str, object]] = response.json()
    return items


def _report(
    client: TestClient, device: Device, checks: list[dict[str, object]]
) -> dict[str, list[dict[str, object]] | list[str]]:
    response = client.post(
        "/v1/memories/staleness",
        headers=device.headers,
        json={"repo": "acme/api", "checks": checks},
    )
    assert response.status_code == 200, response.text
    data: dict[str, list[dict[str, object]] | list[str]] = response.json()
    return data


def test_anchored_lists_only_active_file_anchored_memories_in_scope(
    client: TestClient, device: Device
) -> None:
    anchored = _post(client, device, "routes live in api", file_paths=["src/api.py"])
    _post(client, device, "no anchor here")
    _post(client, device, "other repo", repo="other/repo", file_paths=["x.py"])
    forgotten = _post(client, device, "old anchor", file_paths=["old.py"])
    assert (
        client.post(f"/v1/memories/{forgotten}/forget", headers=device.headers).status_code == 200
    )
    items = _anchored(client, device)
    assert [item["id"] for item in items] == [anchored]
    assert items[0]["file_paths"] == ["src/api.py"]


def test_stale_then_verified_clears_the_stale_mark(client: TestClient, device: Device) -> None:
    memory_id = _post(
        client, device, "routes live in api", file_paths=["src/api.py"], git_commit="abc"
    )
    stale = _report(
        client,
        device,
        [{"memory_id": memory_id, "status": "stale", "reason": "file deleted: src/api.py"}],
    )
    updated = stale["updated"]
    assert isinstance(updated[0], dict)
    assert updated[0]["stale_at"] is not None
    assert updated[0]["stale_reason"] == "file deleted: src/api.py"
    assert _anchored(client, device)[0]["stale_reason"] == "file deleted: src/api.py"

    verified = _report(client, device, [{"memory_id": memory_id, "status": "verified"}])
    row = verified["updated"][0]
    assert isinstance(row, dict)
    assert row["verified_at"] is not None
    assert row["stale_at"] is None
    assert row["stale_reason"] is None


def test_unknown_or_archived_memory_is_reported_not_found(
    client: TestClient, device: Device
) -> None:
    memory_id = _post(client, device, "gone", file_paths=["g.py"])
    client.post(f"/v1/memories/{memory_id}/forget", headers=device.headers)
    result = _report(client, device, [{"memory_id": memory_id, "status": "verified"}])
    assert result["updated"] == []
    assert result["not_found"] == [memory_id]


def test_other_user_cannot_see_or_mark_anchored_memories(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    memory_id = _post(client, device, "routes live in api", file_paths=["src/api.py"])
    other = make_device(service_conn, "other")
    assert _anchored(client, other) == []
    result = _report(client, other, [{"memory_id": memory_id, "status": "stale", "reason": "nope"}])
    assert result["not_found"] == [memory_id]
    row = service_conn.execute(
        "select stale_at from public.memories where id = %s", (memory_id,)
    ).fetchone()
    assert row == (None,)
