"""POST /v1/memories/{id}/forget: archive without deleting, retire profile entries."""

import uuid

import pytest
from fastapi.testclient import TestClient

from somnia.db.client import Conn
from tests.conftest import Device, make_device

pytestmark = pytest.mark.db

CONTENT = "the api uses fastapi with postgres and pgvector"


def _memory_with_profile_entry(client: TestClient, device: Device, conn: Conn) -> str:
    created = client.post(
        "/v1/memories", headers=device.headers, json={"content": CONTENT, "repo": "acme/api"}
    )
    assert created.status_code == 201, created.text
    memory_id = str(created.json()["id"])
    profile = conn.execute(
        "insert into public.project_profiles (user_id, repo) values (%s, 'acme/api') returning id",
        (device.user_id,),
    ).fetchone()
    assert profile is not None
    conn.execute(
        "insert into public.project_profile_entries (profile_id, user_id, section, content,"
        " confidence, source_memory_id) values (%s, %s, 'stack', %s, 0.8, %s)",
        (profile[0], device.user_id, CONTENT, memory_id),
    )
    return memory_id


def _state(conn: Conn, memory_id: str) -> tuple[bool, bool, int]:
    row = conn.execute(
        "select archived_at is not null from public.memories where id = %s", (memory_id,)
    ).fetchone()
    entry = conn.execute(
        "select retired_at is not null from public.project_profile_entries"
        " where source_memory_id = %s",
        (memory_id,),
    ).fetchone()
    count = conn.execute("select count(*) from public.memories").fetchone()
    assert row is not None
    assert entry is not None
    assert count is not None
    return bool(row[0]), bool(entry[0]), int(count[0])


def test_forget_archives_the_memory_and_retires_its_profile_entry(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    memory_id = _memory_with_profile_entry(client, device, service_conn)
    assert _state(service_conn, memory_id) == (False, False, 1)
    response = client.post(
        f"/v1/memories/{memory_id}/forget",
        headers=device.headers,
        json={"reason": "no longer true"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["archived_at"] is not None
    assert _state(service_conn, memory_id) == (True, True, 1)
    context = client.get(
        "/v1/context",
        headers=device.headers,
        params={"repo": "acme/api", "branch": "main", "query": "fastapi postgres"},
    )
    assert context.status_code == 200
    assert CONTENT not in context.text


def test_forget_is_idempotent(client: TestClient, device: Device, service_conn: Conn) -> None:
    memory_id = _memory_with_profile_entry(client, device, service_conn)
    first = client.post(f"/v1/memories/{memory_id}/forget", headers=device.headers)
    second = client.post(f"/v1/memories/{memory_id}/forget", headers=device.headers)
    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert second.json()["archived_at"] == first.json()["archived_at"]
    assert _state(service_conn, memory_id) == (True, True, 1)


def test_forget_unknown_memory_is_404(client: TestClient, device: Device) -> None:
    response = client.post(f"/v1/memories/{uuid.uuid4()}/forget", headers=device.headers)
    assert response.status_code == 404


def test_delete_also_retires_profile_entries(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    memory_id = _memory_with_profile_entry(client, device, service_conn)
    response = client.delete(f"/v1/memories/{memory_id}", headers=device.headers)
    assert response.status_code == 200, response.text
    assert _state(service_conn, memory_id) == (True, True, 1)


def test_other_user_cannot_forget(client: TestClient, device: Device, service_conn: Conn) -> None:
    memory_id = _memory_with_profile_entry(client, device, service_conn)
    other = make_device(service_conn, "other")
    response = client.post(f"/v1/memories/{memory_id}/forget", headers=other.headers)
    assert response.status_code == 404
    assert _state(service_conn, memory_id) == (False, False, 1)
