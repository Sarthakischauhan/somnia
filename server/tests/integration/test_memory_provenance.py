"""Migration 20 provenance: file_paths and git_commit on POST and PATCH /v1/memories."""

import psycopg
import pytest
from fastapi.testclient import TestClient

from somnia.database import Conn
from somnia.memories.provenance import normalize_file_paths
from tests.conftest import Device, TestDatabase

pytestmark = pytest.mark.db


def _post(client: TestClient, device: Device, **body: object) -> dict[str, object]:
    payload: dict[str, object] = {"content": "tests run with uv run pytest", "repo": "acme/api"}
    payload.update(body)
    response = client.post("/v1/memories", headers=device.headers, json=payload)
    assert response.status_code in (200, 201), response.text
    data: dict[str, object] = response.json()
    return data


def test_normalize_file_paths_is_posix_relative_and_deduplicated() -> None:
    assert normalize_file_paths(
        ["./src/a.py", "src\\b.py", "/src/a.py", "src/./c.py", "../etc/passwd", "", "src/b.py"]
    ) == ["src/a.py", "src/b.py", "src/c.py"]


def test_post_stores_normalized_provenance(client: TestClient, device: Device) -> None:
    body = _post(
        client,
        device,
        file_paths=["./src/app.py", "src/app.py", "tests\\test_app.py"],
        git_commit="abc1234",
    )
    assert body["file_paths"] == ["src/app.py", "tests/test_app.py"]
    assert body["git_commit"] == "abc1234"
    assert body["verified_at"] is None
    assert body["stale_at"] is None
    assert body["stale_reason"] is None


def test_dedupe_unions_file_paths_and_clears_stale(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    first = _post(client, device, file_paths=["src/a.py"], git_commit="aaa")
    service_conn.execute(
        "update public.memories set stale_at = now(), stale_reason = 'file deleted' where id = %s",
        (first["id"],),
    )
    again = _post(
        client,
        device,
        content="Tests run with  uv run pytest",
        file_paths=["src/a.py", "src/b.py"],
        git_commit="bbb",
    )
    assert again["id"] == first["id"]
    assert again["file_paths"] == ["src/a.py", "src/b.py"]
    assert again["git_commit"] == "bbb"
    assert again["stale_at"] is None
    assert again["stale_reason"] is None


def test_patch_replaces_provenance_and_clears_stale(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    memory = _post(client, device, file_paths=["src/a.py"])
    service_conn.execute(
        "update public.memories set stale_at = now(), stale_reason = 'file modified' where id = %s",
        (memory["id"],),
    )
    response = client.patch(
        f"/v1/memories/{memory['id']}",
        headers=device.headers,
        json={"file_paths": ["./lib/c.py", "lib/c.py"], "git_commit": "ccc"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["file_paths"] == ["lib/c.py"]
    assert body["git_commit"] == "ccc"
    assert body["stale_at"] is None

    untouched = client.patch(
        f"/v1/memories/{memory['id']}", headers=device.headers, json={"pinned": True}
    )
    assert untouched.json()["file_paths"] == ["lib/c.py"]


def test_provenance_grants(database: TestDatabase) -> None:
    with psycopg.connect(database.service_url, autocommit=True) as conn:
        row = conn.execute(
            "select has_column_privilege('authenticated', 'public.memories', 'file_paths',"
            "   'INSERT'),"
            " has_column_privilege('authenticated', 'public.memories', 'file_paths', 'UPDATE'),"
            " has_column_privilege('authenticated', 'public.memories', 'verified_at', 'UPDATE'),"
            " has_column_privilege('authenticated', 'public.memories', 'stale_at', 'UPDATE'),"
            " has_table_privilege('authenticated', 'public.memories', 'DELETE')"
        ).fetchone()
        index = conn.execute(
            "select indexdef from pg_indexes where indexname = 'memories_file_paths_gin_idx'"
        ).fetchone()
    assert row == (True, True, True, True, False)
    assert index is not None
    assert "gin" in index[0]
