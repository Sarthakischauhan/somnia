"""POST /v1/memories: direct writes, exact-match dedupe, redaction and supersedes_id."""

import pytest
from fastapi.testclient import TestClient

from somnia.db.client import Conn
from tests.conftest import Device, make_device

pytestmark = pytest.mark.db

SECRET = "sk-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"


def _post(client: TestClient, device: Device, **body: object) -> tuple[int, dict[str, object]]:
    payload: dict[str, object] = {"content": "tests run with uv run pytest", "repo": "acme/api"}
    payload.update(body)
    response = client.post("/v1/memories", headers=device.headers, json=payload)
    data: dict[str, object] = response.json()
    return response.status_code, data


def test_insert_returns_201_and_stores_the_memory(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    code, body = _post(client, device, type="procedure", pinned=True)
    assert code == 201, body
    assert body["content"] == "tests run with uv run pytest"
    assert body["type"] == "procedure"
    assert body["pinned"] is True
    assert body["scope"] == "repo"
    row = service_conn.execute(
        "select user_id, confidence from public.memories where id = %s", (body["id"],)
    ).fetchone()
    assert row is not None
    assert row[0] == device.user_id
    assert row[1] == pytest.approx(0.85)


def test_exact_normalized_match_returns_200_and_refreshes(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    code, first = _post(client, device, confidence=0.6)
    assert code == 201
    code, again = _post(
        client, device, content="  Tests   RUN with uv run pytest ", pinned=True, confidence=0.9
    )
    assert code == 200, again
    assert again["id"] == first["id"]
    assert again["pinned"] is True
    assert again["confidence"] == pytest.approx(0.9)
    count = service_conn.execute("select count(*) from public.memories").fetchone()
    assert count == (1,)


def test_same_content_in_another_type_is_not_a_duplicate(
    client: TestClient, device: Device
) -> None:
    assert _post(client, device, type="fact")[0] == 201
    assert _post(client, device, type="decision")[0] == 201


def test_secret_is_redacted_before_storage(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    code, body = _post(client, device, content=f"deploy key is {SECRET} for staging")
    assert code == 201, body
    assert SECRET not in str(body["content"])
    stored = service_conn.execute("select content from public.memories").fetchall()
    assert all(SECRET not in row[0] for row in stored)


def test_content_that_is_only_a_secret_is_rejected_when_redaction_empties_it(
    client: TestClient, device: Device
) -> None:
    response = client.post(
        "/v1/memories", headers=device.headers, json={"content": "   ", "repo": "acme/api"}
    )
    assert response.status_code == 422


def test_scope_must_match_repo_and_branch(client: TestClient, device: Device) -> None:
    assert _post(client, device, scope="global")[0] == 422
    assert _post(client, device, scope="branch")[0] == 422
    assert _post(client, device, scope="global", repo=None)[0] == 201
    assert _post(client, device, scope="branch", branch="feat/x", content="branch note")[0] == 201


def test_supersedes_id_supersedes_atomically_and_logs_a_resolved_conflict(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _, old = _post(client, device, content="deploys go through fly")
    code, new = _post(client, device, content="deploys go through render", supersedes_id=old["id"])
    assert code == 201, new
    row = service_conn.execute(
        "select superseded_by from public.memories where id = %s", (old["id"],)
    ).fetchone()
    assert row is not None
    assert str(row[0]) == new["id"]
    conflict = service_conn.execute(
        "select existing_memory_id, candidate_memory_id, outcome, status, resolution"
        " from public.memory_conflicts"
    ).fetchall()
    assert len(conflict) == 1
    assert str(conflict[0][0]) == old["id"]
    assert str(conflict[0][1]) == new["id"]
    assert conflict[0][2:] == ("superseded", "resolved", "keep_candidate")


def test_failed_supersede_rolls_back_the_insert(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _, old = _post(client, device, content="deploys go through fly")
    archived = client.delete(f"/v1/memories/{old['id']}", headers=device.headers)
    assert archived.status_code == 200
    code, _ = _post(client, device, content="deploys go through render", supersedes_id=old["id"])
    assert code == 422
    count = service_conn.execute("select count(*) from public.memories").fetchone()
    assert count == (1,)


def test_other_users_memory_cannot_be_superseded_or_seen(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    _, mine = _post(client, device, content="deploys go through fly")
    other = make_device(service_conn, "other")
    code, _ = _post(client, other, content="deploys go through render", supersedes_id=mine["id"])
    assert code == 422
    row = service_conn.execute(
        "select superseded_by from public.memories where id = %s", (mine["id"],)
    ).fetchone()
    assert row == (None,)
    listed = client.get("/v1/memories", headers=other.headers)
    assert listed.status_code == 200
    assert "deploys go through fly" not in listed.text
    assert "deploys go through render" not in listed.text


def test_other_users_identical_content_is_not_deduplicated(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    assert _post(client, device)[0] == 201
    other = make_device(service_conn, "other")
    assert _post(client, other)[0] == 201
