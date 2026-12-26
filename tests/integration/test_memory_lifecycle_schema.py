"""Migration 18: procedure type, pinned, validity window, and the column grants behind
PATCH /v1/memories/{id} pinned and valid_until."""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import errors

from somnia.db.client import Conn, user_transaction
from somnia.db.vectors import to_vector_literal
from tests.conftest import Device, TestDatabase, make_device
from tests.fixtures.providers import FakeEmbedder

pytestmark = pytest.mark.db


def _memory(conn: Conn, device: Device, content: str = "run migrations before tests") -> str:
    row = conn.execute(
        "insert into public.memories (user_id, type, scope, repo, content, embedding)"
        " values (%s, 'fact', 'repo', 'acme/api', %s, %s::extensions.vector) returning id",
        (device.user_id, content, to_vector_literal(FakeEmbedder().embed([content])[0])),
    ).fetchone()
    assert row is not None
    return str(row[0])


def test_procedure_type_is_accepted_and_unknown_types_are_not(
    service_conn: Conn, device: Device
) -> None:
    memory_id = _memory(service_conn, device)
    service_conn.execute(
        "update public.memories set type = 'procedure' where id = %s", (memory_id,)
    )
    with pytest.raises(errors.CheckViolation):
        service_conn.execute(
            "update public.memories set type = 'recipe' where id = %s", (memory_id,)
        )


def test_validity_window_must_end_after_it_starts(service_conn: Conn, device: Device) -> None:
    memory_id = _memory(service_conn, device)
    row = service_conn.execute(
        "select pinned, valid_from, valid_until from public.memories where id = %s", (memory_id,)
    ).fetchone()
    assert row is not None
    assert row[0] is False
    assert row[1] is not None
    assert row[2] is None
    with pytest.raises(errors.CheckViolation):
        service_conn.execute(
            "update public.memories set valid_until = valid_from where id = %s", (memory_id,)
        )


def test_pinned_active_index_exists(service_conn: Conn) -> None:
    row = service_conn.execute(
        "select indexdef from pg_indexes where indexname = 'memories_pinned_active_idx'"
    ).fetchone()
    assert row is not None
    assert "pinned" in row[0]


def test_api_role_may_update_pinned_and_valid_until_but_not_valid_from(
    database: TestDatabase,
) -> None:
    with psycopg.connect(database.service_url, autocommit=True) as conn:
        privileges = conn.execute(
            "select has_column_privilege('authenticated', 'public.memories', 'pinned', 'UPDATE'),"
            " has_column_privilege('authenticated', 'public.memories', 'valid_until', 'UPDATE'),"
            " has_column_privilege('authenticated', 'public.memories', 'valid_from', 'UPDATE'),"
            " has_column_privilege('authenticated', 'public.memories', 'superseded_by', 'UPDATE')"
        ).fetchone()
    assert privileges == (True, True, False, False)


def test_patch_pins_sets_and_clears_valid_until(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    memory_id = _memory(service_conn, device)
    until = datetime.now(UTC) + timedelta(days=3)
    patched = client.patch(
        f"/v1/memories/{memory_id}",
        headers=device.headers,
        json={"pinned": True, "valid_until": until.isoformat(), "type": "procedure"},
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["pinned"] is True
    assert body["type"] == "procedure"
    assert datetime.fromisoformat(body["valid_until"]) == until

    untouched = client.patch(
        f"/v1/memories/{memory_id}", headers=device.headers, json={"content": "run migrations"}
    )
    assert untouched.status_code == 200, untouched.text
    assert untouched.json()["pinned"] is True
    assert untouched.json()["valid_until"] is not None

    cleared = client.patch(
        f"/v1/memories/{memory_id}",
        headers=device.headers,
        json={"pinned": False, "valid_until": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["pinned"] is False
    assert cleared.json()["valid_until"] is None


def test_patch_rejects_valid_until_before_valid_from(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    memory_id = _memory(service_conn, device)
    response = client.patch(
        f"/v1/memories/{memory_id}",
        headers=device.headers,
        json={"valid_until": "2000-01-01T00:00:00Z"},
    )
    assert response.status_code == 422, response.text
    row = service_conn.execute(
        "select valid_until from public.memories where id = %s", (memory_id,)
    ).fetchone()
    assert row == (None,)


def test_patch_cannot_pin_another_users_memory(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    memory_id = _memory(service_conn, device)
    other = make_device(service_conn, "other")
    response = client.patch(
        f"/v1/memories/{memory_id}", headers=other.headers, json={"pinned": True}
    )
    assert response.status_code == 404
    row = service_conn.execute(
        "select pinned from public.memories where id = %s", (memory_id,)
    ).fetchone()
    assert row == (False,)


def test_owner_update_under_rls_cannot_touch_valid_from(
    database: TestDatabase, device: Device, service_conn: Conn
) -> None:
    memory_id = _memory(service_conn, device)
    with (
        psycopg.connect(database.api_url, autocommit=True) as conn,
        pytest.raises(errors.InsufficientPrivilege),
        user_transaction(conn, device.user_id, device.device_id),
    ):
        conn.execute("update public.memories set valid_from = now() where id = %s", (memory_id,))
