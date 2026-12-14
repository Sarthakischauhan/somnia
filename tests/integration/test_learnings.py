"""Project learnings (profile entries) curated from the dashboard, and how those choices
survive the incremental profile rebuild."""

from datetime import timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from somnia.config import DreamPolicy
from somnia.db.client import Conn, user_transaction
from somnia.memory.dreaming import run_dream
from somnia.memory.profile_builder import rebuild_profile
from tests.conftest import FIXED_NOW, Device, TestDatabase, make_device, post_session
from tests.fixtures.providers import FakeEmbedder, FakeLlm

pytestmark = pytest.mark.db


def _learnings(client: TestClient, device: Device, **params: Any) -> list[dict[str, Any]]:
    response = client.get("/v1/project-learnings", headers=device.headers, params=params)
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


def _by_content(items: list[dict[str, Any]], content: str) -> dict[str, Any]:
    return next(item for item in items if item["content"] == content)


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


def _rebuild(conn: Conn, device: Device) -> None:
    later = FIXED_NOW + timedelta(days=400)
    rebuild_profile(conn, device.user_id, "acme/api", FakeLlm(), later)


@pytest.mark.usefixtures("profile")
def test_learnings_filter_search_and_sort_across_repos(client: TestClient, device: Device) -> None:
    everything = _learnings(client, device, sort="section", order="asc")
    assert {item["repo"] for item in everything} == {"acme/api", "acme/web"}
    sections = [item["section"] for item in everything]
    assert sections == sorted(sections)
    web = _learnings(client, device, repo="acme/web", section="pitfalls")
    assert [i["content"] for i in web] == ["vitest needs jsdom"]
    counts = client.get(
        "/v1/project-learnings",
        headers=device.headers,
        params={"repo": "acme/web", "section": "pitfalls"},
    ).json()["sections"]
    assert counts == {"pitfalls": 1, "open_work": 1}
    decisions = _learnings(client, device, repo="acme/api", section="decisions", q="sha256")
    assert [i["content"] for i in decisions] == ["device tokens are stored hashed with sha256"]
    bad = client.get("/v1/project-learnings", headers=device.headers, params={"sort": "id"})
    assert bad.status_code == 422


@pytest.mark.usefixtures("profile")
def test_pinned_section_and_memory_edit_survive_rebuild(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    items = _learnings(client, device, repo="acme/api")
    convention = _by_content(items, "every module is mypy strict")
    decision = _by_content(items, "device tokens are stored hashed")
    moved = client.patch(
        f"/v1/project-learnings/{convention['id']}",
        headers=device.headers,
        json={"section": "pitfalls"},
    )
    assert moved.status_code == 200, moved.text
    assert (moved.json()["section"], moved.json()["section_pinned"]) == ("pitfalls", True)
    reworded = client.patch(
        f"/v1/project-learnings/{decision['id']}",
        headers=device.headers,
        json={"content": "device tokens are stored as sha256 hashes"},
    )
    assert reworded.status_code == 200, reworded.text
    source = client.get(f"/v1/memories/{decision['source_memory_id']}", headers=device.headers)
    assert source.json()["memory"]["content"] == "device tokens are stored as sha256 hashes"

    # A later change to the convention's memory makes the rebuild rewrite its entry.
    touched = client.patch(
        f"/v1/memories/{convention['source_memory_id']}",
        headers=device.headers,
        json={"confidence": 0.95},
    )
    assert touched.status_code == 200, touched.text
    _rebuild(service_conn, device)
    after = _learnings(client, device, repo="acme/api")
    rebuilt = _by_content(after, "every module is mypy strict")
    assert (rebuilt["section"], rebuilt["confidence"]) == ("pitfalls", pytest.approx(0.95))
    assert _by_content(after, "device tokens are stored as sha256 hashes")["section"] == "decisions"


@pytest.mark.usefixtures("profile")
def test_pinned_section_can_be_unpinned(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    entry = _by_content(_learnings(client, device, repo="acme/api"), "every module is mypy strict")
    path = f"/v1/project-learnings/{entry['id']}"

    def pinned() -> tuple[str, bool]:
        items = _learnings(client, device, repo="acme/api", include_retired=True)
        body = next(item for item in items if item["id"] == entry["id"])
        return body["section"], body["section_pinned"]

    moved = client.patch(path, headers=device.headers, json={"section": "pitfalls"})
    assert (moved.json()["section"], moved.json()["section_pinned"]) == ("pitfalls", True)
    # A later patch that does not mention the pin leaves it pinned.
    kept = client.patch(path, headers=device.headers, json={"content": entry["content"]})
    assert kept.json()["section_pinned"] is True

    unpinned = client.patch(path, headers=device.headers, json={"section_pinned": False})
    assert unpinned.status_code == 200, unpinned.text
    assert pinned() == ("pitfalls", False)
    client.patch(
        f"/v1/memories/{entry['source_memory_id']}",
        headers=device.headers,
        json={"confidence": 0.95},
    )
    _rebuild(service_conn, device)
    # Unpinned, the rebuild classifies the section again (a convention goes to conventions).
    assert pinned() == ("conventions", False)

    repinned = client.patch(path, headers=device.headers, json={"section_pinned": True})
    assert repinned.json()["section_pinned"] is True


@pytest.mark.usefixtures("profile")
def test_retired_learning_stays_retired_and_keeps_its_memory(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    entry = _by_content(_learnings(client, device), "every module is mypy strict")
    stranger = make_device(service_conn, "stranger")
    path = f"/v1/project-learnings/{entry['id']}"
    assert client.delete(path, headers=stranger.headers).status_code == 404
    retired = client.delete(path, headers=device.headers)
    assert retired.status_code == 200, retired.text
    assert retired.json()["user_retired"] is True
    memory_path = f"/v1/memories/{entry['source_memory_id']}"
    client.patch(memory_path, headers=device.headers, json={"confidence": 0.9})
    _rebuild(service_conn, device)
    contents = [i["content"] for i in _learnings(client, device)]
    assert "every module is mypy strict" not in contents
    assert client.get(memory_path, headers=device.headers).json()["memory"]["archived_at"] is None
    archived = _learnings(client, device, include_retired=True)
    assert _by_content(archived, "every module is mypy strict")["retired_at"] is not None
    restored = client.patch(path, headers=device.headers, json={"retired": False})
    assert (restored.json()["retired_at"], restored.json()["user_retired"]) == (None, False)


@pytest.mark.usefixtures("profile")
def test_merge_learnings_retires_duplicates_and_merges_their_memories(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    items = _learnings(client, device)
    keep = _by_content(items, "device tokens are stored hashed with sha256")
    dup = _by_content(items, "device tokens are stored hashed")
    web = _by_content(items, "vitest needs jsdom")
    body = {"keep_id": keep["id"], "merge_ids": [dup["id"]]}
    stranger = make_device(service_conn, "stranger")
    merge = "/v1/project-learnings/merge"
    assert client.post(merge, headers=stranger.headers, json=body).status_code == 404
    cross_repo = {"keep_id": keep["id"], "merge_ids": [web["id"]]}
    assert client.post(merge, headers=device.headers, json=cross_repo).status_code == 404

    merged = client.post(merge, headers=device.headers, json=body)
    assert merged.status_code == 200, merged.text
    assert merged.json()["id"] == keep["id"]
    # The keeper absorbs the retired duplicate's confidence and sessions (migration 16).
    assert merged.json()["confidence"] == pytest.approx(max(keep["confidence"], dup["confidence"]))
    assert set(dup["source_session_ids"]) <= set(merged.json()["source_session_ids"])
    contents = [i["content"] for i in _learnings(client, device)]
    assert "device tokens are stored hashed" not in contents
    superseded = service_conn.execute(
        "select superseded_by from public.memories where id = %s", (dup["source_memory_id"],)
    ).fetchone()
    assert superseded is not None
    assert str(superseded[0]) == keep["source_memory_id"]
    assert client.post(merge, headers=device.headers, json=body).status_code == 404


@pytest.mark.usefixtures("profile")
def test_failed_memory_merge_aborts_the_learning_merge(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    items = _learnings(client, device)
    keep = _by_content(items, "device tokens are stored hashed with sha256")
    dup = _by_content(items, "device tokens are stored hashed")
    service_conn.execute(
        "update public.memories set archived_at = now() where id = %s", (dup["source_memory_id"],)
    )
    response = client.post(
        "/v1/project-learnings/merge",
        headers=device.headers,
        json={"keep_id": keep["id"], "merge_ids": [dup["id"]]},
    )
    assert response.status_code == 409, response.text
    after = _learnings(client, device)
    assert dup["id"] in [item["id"] for item in after]  # not retired: the whole merge rolled back


@pytest.mark.usefixtures("profile")
def test_api_role_cannot_write_entry_confidence_or_sessions(
    client: TestClient, device: Device, database: TestDatabase
) -> None:
    entry = _by_content(_learnings(client, device, repo="acme/api"), "every module is mypy strict")
    with psycopg.connect(database.api_url, autocommit=True) as conn:
        for column, value in (("confidence", "0.1"), ("source_session_ids", "'{}'")):
            with (
                pytest.raises(psycopg.errors.InsufficientPrivilege),
                user_transaction(conn, device.user_id),
            ):
                conn.execute(
                    f"update public.project_profile_entries set {column} = {value} where id = %s",
                    (entry["id"],),
                )
        # The columns curation edits stay writable.
        with user_transaction(conn, device.user_id):
            conn.execute(
                "update public.project_profile_entries set section_pinned = false where id = %s",
                (entry["id"],),
            )


@pytest.mark.usefixtures("profile")
def test_api_role_cannot_set_confidence_or_sessions_through_absorb(
    client: TestClient, device: Device, service_conn: Conn, database: TestDatabase
) -> None:
    items = _learnings(client, device, repo="acme/api")
    keep = _by_content(items, "every module is mypy strict")
    active = _by_content(items, "device tokens are stored hashed")
    stranger = make_device(service_conn, "stranger")
    before = service_conn.execute(
        "select confidence, source_session_ids from public.project_profile_entries where id = %s",
        (keep["id"],),
    ).fetchone()
    with psycopg.connect(database.api_url, autocommit=True) as conn:
        # The old signature took the values themselves; it no longer exists.
        with (
            pytest.raises(psycopg.errors.UndefinedFunction),
            user_transaction(conn, device.user_id),
        ):
            conn.execute(
                "select public.somnia_absorb_learnings(%s, 1.0::real, %s::uuid[])",
                (keep["id"], []),
            )
        # Neither the keeper itself, an entry not retired by a merge, nor someone else's
        # entry lends its values.
        for merged, user in (
            ([keep["id"]], device.user_id),
            ([active["id"]], device.user_id),
            ([active["id"]], stranger.user_id),
        ):
            with user_transaction(conn, user):
                conn.execute(
                    "select public.somnia_absorb_learnings(%s, %s::uuid[])", (keep["id"], merged)
                )
    after = service_conn.execute(
        "select confidence, source_session_ids from public.project_profile_entries where id = %s",
        (keep["id"],),
    ).fetchone()
    assert after == before
