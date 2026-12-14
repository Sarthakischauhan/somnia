"""A repo-scoped dream: its tools see, and its plan may touch, only that repo (every
branch) and global memories."""

import json

import pytest

from somnia.db.client import Conn
from somnia.dream.plan import parse_plan
from somnia.dream.review import review_plan
from somnia.dream.run import pending_sessions
from somnia.dream.tools import DreamTools
from tests.conftest import FIXED_NOW
from tests.fixtures.dream_fixture import Seeded, load_fixture, seed
from tests.fixtures.providers import FakeEmbedder

pytestmark = pytest.mark.db


@pytest.fixture
def seeded(service_conn: Conn) -> Seeded:
    return seed(service_conn, load_fixture(), FIXED_NOW)


def test_a_repo_scoped_run_sees_and_touches_only_its_repo_and_global(
    service_conn: Conn, seeded: Seeded
) -> None:
    m, s = seeded.memories, seeded.sessions
    user = seeded.users["main"]
    tools = DreamTools(service_conn, user, FakeEmbedder(), "acme/api")
    with pytest.raises(PermissionError):
        tools.search_memories("pnpm", "acme/web", "main")
    with pytest.raises(LookupError):
        tools.get_memory(str(m["w-pnpm"]))
    with pytest.raises(LookupError):
        tools.read_session_evidence(str(s["s-pnpm"]))
    assert json.loads(tools.list_neighbors(str(m["w-pnpm"]))) == []
    assert json.loads(tools.get_memory(str(m["g-commits"])))["scope"] == "global"
    assert json.loads(tools.get_memory(str(m["b-ruff-a"])))["repo"] == "acme/api"
    sessions = pending_sessions(service_conn, user, "acme/api")

    def merge(keep: str, dup: str) -> dict[str, object]:
        cite = [f"memory:{m[keep]}", f"memory:{m[dup]}"]
        return {
            "kind": "merge",
            "keep_id": str(m[keep]),
            "merge_ids": [str(m[dup])],
            "content": None,
            "rationale": "dup",
            "evidence": cite,
        }

    plan = parse_plan(
        json.dumps({"actions": [merge("w-pnpm", "w-pnpm-dup"), merge("m-pytest", "m-pytest-dup")]})
    )
    review = review_plan(service_conn, user, plan, sessions, "acme/api")
    assert [index for index, _ in review.actions] == [1]
    assert [r.reason for r in review.rejected] == [
        "out of scope: this dream covers repo acme/api and global memories only"
    ]
    unscoped = review_plan(service_conn, user, plan, sessions)
    assert [index for index, _ in unscoped.actions] == [0, 1]
