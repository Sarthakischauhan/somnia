"""Dream agent end to end against the scripted model: tools stay read-only and user-scoped,
the plan is reviewed and applied through the locked paths, bounds stop a run cleanly, and a
dry run writes nothing. Scripted-model runs test plumbing, not quality."""

import json
from collections.abc import Iterator
from uuid import UUID, uuid4

import psycopg
import pytest
from pydantic import SecretStr

from somnia.config import DreamPolicy, ProviderSettings
from somnia.database import Conn
from somnia.dream.agent import DreamAgent
from somnia.dream.apply import apply_review
from somnia.dream.dreaming import run_dream
from somnia.dream.plan import parse_plan
from somnia.dream.review import review_plan
from somnia.dream.run import dry_run, pending_sessions, propose
from somnia.dream.tools import DreamTools
from somnia.memories.inference import SymphonyLlm
from somnia.memories.run_log import DreamCounts
from tests.conftest import FIXED_NOW, TestDatabase
from tests.fixtures.dream_fixture import Seeded, load_fixture, score, seed
from tests.fixtures.providers import FakeEmbedder, FakeLlm
from tests.fixtures.scripted_model import TRANSPORT

pytestmark = pytest.mark.db

POLICY = DreamPolicy(dream_mode="agent")


@pytest.fixture
def llm() -> Iterator[SymphonyLlm]:
    settings = ProviderSettings(
        llm_base_url="https://scripted.invalid/v1",
        llm_api_key=SecretStr("scripted"),
        chat_model="scripted",
    )
    with SymphonyLlm(settings, transport=TRANSPORT) as model:
        yield model


@pytest.fixture
def seeded(service_conn: Conn) -> Seeded:
    return seed(service_conn, load_fixture(), FIXED_NOW)


def _counts(conn: Conn) -> tuple[int, ...]:
    row = conn.execute(
        "select (select count(*) from public.memories), (select count(*) from public.checkpoints),"
        " (select count(*) from public.memory_conflicts), (select count(*) from public.dream_runs),"
        " (select count(*) from public.events where dreamed),"
        " (select count(*) from public.memories where superseded_by is not null)"
    ).fetchone()
    assert row is not None
    return tuple(int(v) for v in row)


def test_agent_dream_applies_plan_through_locked_paths(
    service_conn: Conn, seeded: Seeded, llm: SymphonyLlm
) -> None:
    agent = DreamAgent(llm, POLICY)
    run_dream(service_conn, FakeLlm(), FakeEmbedder(), POLICY, FIXED_NOW, agent=agent)
    run = service_conn.execute(
        "select status, error, dream_mode, agent_turns, agent_tool_calls, agent_tokens,"
        " actions_applied, actions_rejected, rejected_actions from public.dream_runs"
        " where user_id = %s",
        (seeded.users["main"],),
    ).fetchone()
    assert run is not None
    status, error, mode, turns, tool_calls, tokens, applied, rejected, reasons = run
    assert (status, error, mode) == ("succeeded", None, "agent")
    assert turns == 3
    assert tool_calls > 0
    assert tokens > 0
    assert applied > 0
    # The naive script proposes the cross-repo merge; review refuses it.
    assert rejected >= 1
    assert any(r["reason"].startswith("cross-scope") for r in reasons)
    result = score(service_conn, load_fixture(), seeded)
    assert result.wrong_repo_merges == 0
    assert result.wrong_user_merges == 0
    assert result.merge_recall == 1.0
    assert result.flag_recall == 1.0
    assert result.promote_recall == 1.0
    other = seeded.memories["x-pytest"]
    assert service_conn.execute(
        "select superseded_by is null and archived_at is null from public.memories where id = %s",
        (other,),
    ).fetchone() == (True,)
    assert service_conn.execute("select count(*) from public.events where not dreamed").fetchone()
    undreamt = service_conn.execute(
        "select count(*) from public.events e join public.sessions s on s.id = e.session_id"
        " where s.user_id = %s and not e.dreamed",
        (seeded.users["main"],),
    ).fetchone()
    assert undreamt == (0,)
    usage = service_conn.execute(
        "select sum(requests), sum(input_tokens) from public.model_usage where user_id = %s",
        (seeded.users["main"],),
    ).fetchone()
    assert usage is not None
    assert usage[0] == 3
    assert usage[1] > 0


def test_tools_are_read_only_and_user_scoped(service_conn: Conn, seeded: Seeded) -> None:
    tools = DreamTools(service_conn, seeded.users["main"], FakeEmbedder())
    with pytest.raises(LookupError):
        tools.get_memory(str(seeded.memories["x-pytest"]))
    with tools._read_only() as conn, pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        conn.execute("update public.memories set content = 'x'")
    neighbors = json.loads(tools.list_neighbors(str(seeded.memories["m-pytest"])))
    homes = {(n["repo"], n["branch"]) for n in neighbors}
    assert homes <= {("acme/api", None), (None, None)}
    hits = json.loads(tools.search_memories("pytest postgres", "acme/api", "main"))
    ids = {UUID(h["id"]) for h in hits}
    assert seeded.memories["m-pytest"] in ids
    assert not ids & {seeded.memories["w-pytest"], seeded.memories["x-pytest"]}
    evidence = json.loads(tools.read_session_evidence(str(seeded.sessions["s-deploy"])))
    assert evidence["events"][1]["text"].startswith("[message:user] remember:")


def test_review_rejects_uncited_unknown_cross_scope_and_foreign(
    service_conn: Conn, seeded: Seeded
) -> None:
    m, s = seeded.memories, seeded.sessions
    user = seeded.users["main"]
    sessions = pending_sessions(service_conn, user, None)
    event = service_conn.execute(
        "select id from public.events where session_id = %s order by seq desc limit 1",
        (s["s-deploy"],),
    ).fetchone()
    assert event is not None
    cite = [f"memory:{m['m-pytest']}"]
    plan = parse_plan(
        json.dumps(
            {
                "new_memories": [
                    {
                        "ref": "new:0",
                        "session_id": str(s["s-deploy"]),
                        "type": "fact",
                        "scope": "repo",
                        "content": "x",
                        "confidence": 0.5,
                        "evidence": [],
                    },
                    {
                        "ref": "new:1",
                        "session_id": str(uuid4()),
                        "type": "fact",
                        "scope": "repo",
                        "content": "y",
                        "confidence": 0.5,
                        "evidence": [f"event:{event[0]}"],
                    },
                ],
                "actions": [
                    {
                        "kind": "merge",
                        "keep_id": str(m["m-pytest"]),
                        "merge_ids": [str(m["m-pytest-dup"])],
                        "evidence": [],
                    },
                    {
                        "kind": "merge",
                        "keep_id": str(m["m-pytest"]),
                        "merge_ids": [str(m["w-pytest"])],
                        "evidence": cite,
                    },
                    {
                        "kind": "merge",
                        "keep_id": str(m["m-pytest"]),
                        "merge_ids": [str(m["x-pytest"])],
                        "evidence": cite,
                    },
                    {
                        "kind": "flag",
                        "existing_id": str(m["m-pytest"]),
                        "candidate_id": "new:0",
                        "evidence": cite,
                    },
                    {
                        "kind": "link",
                        "a_id": str(m["m-pytest"]),
                        "b_id": str(m["m-auth"]),
                        "evidence": [f"memory:{m['x-pytest']}"],
                    },
                    {"kind": "teleport", "memory_id": str(m["m-pytest"])},
                    {
                        "kind": "promote_to_learning",
                        "memory_id": str(m["g-commits"]),
                        "section": "conventions",
                        "evidence": cite,
                    },
                ],
            }
        )
    )
    review = review_plan(service_conn, user, plan, sessions)
    reasons = sorted((r.section, r.index, r.reason.split(":")[0]) for r in review.rejected)
    assert reasons == [
        ("actions", 0, "uncited"),
        ("actions", 1, "cross-scope"),
        ("actions", 2, f"unknown or inactive memory {m['x-pytest']}"),
        ("actions", 3, "unknown or inactive memory new"),
        ("actions", 4, "evidence cites a memory or event the user does not own"),
        ("actions", 5, "invalid"),
        ("actions", 6, "a global memory is not a project learning"),
        ("new_memories", 0, "uncited"),
        ("new_memories", 1, "session is not part of this dream"),
    ]
    assert review.actions == []
    assert review.new_memories == []


def test_plan_that_is_not_json_is_rejected_whole() -> None:
    plan = parse_plan("I merged everything for you.")
    assert [r.section for r in plan.rejected] == ["plan"]


def test_bound_stops_the_run_and_applies_nothing(
    service_conn: Conn, seeded: Seeded, llm: SymphonyLlm
) -> None:
    policy = POLICY.model_copy(update={"agent_max_tool_calls": 2})
    before = _counts(service_conn)
    run_dream(
        service_conn, FakeLlm(), FakeEmbedder(), policy, FIXED_NOW, agent=DreamAgent(llm, policy)
    )
    run = service_conn.execute(
        "select status, error, agent_tool_calls from public.dream_runs where user_id = %s",
        (seeded.users["main"],),
    ).fetchone()
    assert run is not None
    assert run[:2] == ("failed", "HarnessLimitExceeded:max_tool_calls")
    after = _counts(service_conn)
    assert after[:3] == before[:3]
    assert after[4:] == before[4:]


def test_dry_run_writes_only_its_usage(
    service_conn: Conn, seeded: Seeded, llm: SymphonyLlm
) -> None:
    user = seeded.users["main"]
    before = _counts(service_conn)
    proposal, _ = dry_run(service_conn, DreamAgent(llm, POLICY), FakeEmbedder(), POLICY, user, None)
    assert proposal.review.actions
    assert proposal.outcome.steps
    assert _counts(service_conn) == before
    usage = service_conn.execute(
        "select sum(requests), sum(input_tokens + output_tokens) from public.model_usage"
        " where user_id = %s",
        (user,),
    ).fetchone()
    assert usage == (proposal.outcome.usage.turns, proposal.outcome.usage.total_tokens)
    assert llm.calls == []


def test_apply_rejects_a_merge_whose_memory_changed_after_review(
    service_conn: Conn, seeded: Seeded, llm: SymphonyLlm, database: TestDatabase
) -> None:
    user = seeded.users["main"]
    proposal = propose(service_conn, DreamAgent(llm, POLICY), FakeEmbedder(), POLICY, user, None)
    service_conn.execute(
        "update public.memories set archived_at = now() where id = %s",
        (seeded.memories["m-pytest-dup"],),
    )
    late, _ = apply_review(
        service_conn,
        user,
        proposal.review,
        proposal.sessions,
        FakeEmbedder(),
        FIXED_NOW,
        DreamCounts(),
        0.1,
    )
    assert [r.reason for r in late if r.kind == "merge"] == ["a merged memory is no longer active"]
    with psycopg.connect(database.service_url, autocommit=True) as other:
        assert other.execute(
            "select pg_try_advisory_lock(hashtextextended(%s, 0))", (str(user),)
        ).fetchone() == (True,)


def test_supersede_and_link_go_through_conflict_paths(service_conn: Conn, seeded: Seeded) -> None:
    m, s = seeded.memories, seeded.sessions
    user = seeded.users["main"]
    sessions = pending_sessions(service_conn, user, None)
    event = service_conn.execute(
        "select id from public.events where session_id = %s order by seq desc limit 1",
        (s["s-no-poll"],),
    ).fetchone()
    assert event is not None
    plan = parse_plan(
        json.dumps(
            {
                "new_memories": [
                    {
                        "ref": "new:0",
                        "session_id": str(s["s-no-poll"]),
                        "type": "fact",
                        "scope": "repo",
                        "content": "the worker listens for notify events",
                        "confidence": 0.7,
                        "evidence": [f"event:{event[0]}"],
                    }
                ],
                "actions": [
                    {
                        "kind": "supersede",
                        "old_id": str(m["m-poll"]),
                        "new_id": "new:0",
                        "rationale": "replaced by notify",
                        "evidence": [f"event:{event[0]}"],
                    },
                    {
                        "kind": "link",
                        "a_id": str(m["m-auth"]),
                        "b_id": str(m["m-snake"]),
                        "rationale": "both api rules",
                        "evidence": [f"memory:{m['m-auth']}"],
                    },
                ],
            }
        )
    )
    review = review_plan(service_conn, user, plan, sessions)
    counts = DreamCounts()
    late, _ = apply_review(
        service_conn, user, review, sessions, FakeEmbedder(), FIXED_NOW, counts, 0.1
    )
    assert late == []
    assert review.rejected == []
    assert (counts.memories_added, counts.memories_superseded, counts.memories_coexisting) == (
        1,
        1,
        1,
    )
    conflicts = service_conn.execute(
        "select outcome, status, resolution from public.memory_conflicts order by outcome"
    ).fetchall()
    assert conflicts == [("coexist", "resolved", None), ("flagged", "resolved", "keep_candidate")]
    replaced = service_conn.execute(
        "select n.content from public.memories o join public.memories n on n.id = o.superseded_by"
        " where o.id = %s",
        (m["m-poll"],),
    ).fetchone()
    assert replaced == ("the worker listens for notify events",)


def test_one_learning_promoted_from_two_branches_lifts_to_one_repo_memory(
    service_conn: Conn, seeded: Seeded, llm: SymphonyLlm
) -> None:
    run_dream(
        service_conn, FakeLlm(), FakeEmbedder(), POLICY, FIXED_NOW, agent=DreamAgent(llm, POLICY)
    )
    same_home = service_conn.execute(
        "select content, repo, branch, scope from public.memories where user_id = %s"
        " and superseded_by is null and archived_at is null"
        " group by 1, 2, 3, 4 having count(*) > 1",
        (seeded.users["main"],),
    ).fetchall()
    assert same_home == []
