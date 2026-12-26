"""A scripted OpenAI-compatible model for plumbing tests and the offline dream eval.

It answers the pipeline's three single-turn prompts with FakeLlm's rules and drives the dream
agent through a fixed, naive policy: read every session and the neighbours of every changed
memory, search for each new statement, then propose merges, flags and promotions from word
overlap. It ignores repos on purpose, so the review and the locked merge must refuse its
cross-repo proposals. Its numbers measure the plumbing, never model quality.

Usage is reported per request as tiktoken o200k_base counts of the request and the reply.
"""

import json
import re
from collections.abc import Iterator
from itertools import combinations
from typing import Any

import httpx
import tiktoken

from somnia.memories.models import ProfileItem
from tests.fixtures.providers import FakeEmbedder, FakeLlm

_ENCODING = tiktoken.get_encoding("o200k_base")
_WORD = re.compile(r"[a-z0-9_]+")
_NEGATIONS = frozenset({"not", "never", "no", "dont", "don", "cannot"})
_STATEMENT = re.compile(r"\b(remember|convention|decision|gotcha|todo):\s*(?P<text>.+)$")
_KINDS = {"remember": "fact", "convention": "convention", "decision": "decision"}
_SECTIONS = {"fact": "architecture", "convention": "conventions", "decision": "decisions"}
_FAKE = FakeLlm()

Json = dict[str, Any]


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _overlap(a: str, b: str) -> tuple[float, bool]:
    """Jaccard of the word sets, and whether exactly one side is negated."""
    x, y = _words(a), _words(b)
    return len(x & y) / len(x | y) if x | y else 1.0, bool(x & _NEGATIONS) != bool(y & _NEGATIONS)


def _text(message: Json) -> str:
    content = message.get("content")
    return content if isinstance(content, str) else ""


def _pipeline_reply(system: str, user: str) -> str:
    if system.startswith("You consolidate"):
        return _FAKE.summarize_session(user).model_dump_json()
    if system.startswith("Compare an EXISTING"):
        existing, _, rest = user.removeprefix("EXISTING:\n").partition("\n\nCANDIDATE (scope=")
        scope, _, candidate = rest.partition("):\n")
        decision = _FAKE.reconcile(existing, candidate, "branch" if scope == "branch" else "repo")
        return decision.model_dump_json()
    items = []
    for line in user.splitlines():
        kind, _, content = line.partition(". (")[2].partition(") ")
        items.append(ProfileItem.model_validate({"type": kind, "content": content}))
    return json.dumps({"sections": _FAKE.classify_profile(items)})


class _Turn:
    """What the agent has seen so far, rebuilt from the conversation."""

    def __init__(self, messages: list[Json]) -> None:
        brief_text = _text(messages[1]).partition("BRIEF_JSON: ")[2]
        self.brief: Json = json.loads(brief_text)
        self.stage = sum(1 for m in messages if m.get("role") == "assistant")
        names: dict[str, str] = {}
        for message in messages:
            for call in message.get("tool_calls") or []:
                if isinstance(call, dict) and isinstance(call.get("function"), dict):
                    function = call["function"]
                    assert isinstance(function, dict)
                    names[str(call.get("id"))] = str(function.get("name"))
        self.results: list[tuple[str, Any]] = [
            (names.get(str(m.get("tool_call_id")), "?"), json.loads(_text(m)))
            for m in messages
            if m.get("role") == "tool" and _text(m).startswith(("[", "{"))
        ]

    def of(self, name: str) -> list[Any]:
        return [result for tool, result in self.results if tool == name]


def _call(name: str, **arguments: Any) -> Json:
    return {"name": name, "arguments": arguments}


def _statements(turn: _Turn) -> list[Json]:
    found: list[Json] = []
    for evidence in turn.of("read_session_evidence"):
        assert isinstance(evidence, dict)
        for event in evidence["events"] or []:
            assert isinstance(event, dict)
            match = _STATEMENT.search(str(event["text"]))
            if match and match[1] in _KINDS:
                found.append(
                    {
                        "session_id": evidence["session_id"],
                        "repo": evidence["repo"],
                        "branch": evidence["branch"],
                        "event_id": event["id"],
                        "type": _KINDS[match[1]],
                        "content": match["text"].strip(),
                    }
                )
    return found


def _plan(turn: _Turn) -> Json:
    statements = _statements(turn)
    actions: list[Json] = []
    consumed: set[str] = set()
    new_memories: list[Json] = []
    for index, (statement, hits) in enumerate(
        zip(statements, turn.of("search_memories"), strict=False)
    ):
        ref = f"new:{index}"
        new_memories.append(
            {
                "ref": ref,
                "session_id": statement["session_id"],
                "type": statement["type"],
                "scope": "repo",
                "content": statement["content"],
                "confidence": 0.6,
                "evidence": [f"event:{statement['event_id']}"],
            }
        )
        assert isinstance(hits, list)
        scored = [
            (_overlap(str(statement["content"]), str(h["content"])), h)
            for h in hits
            if isinstance(h, dict)
        ]
        if not scored:
            continue
        (jaccard, negated), hit = max(scored, key=lambda pair: pair[0][0])
        cite = [f"event:{statement['event_id']}", f"memory:{hit['id']}"]
        if jaccard >= 0.6 and not negated:
            actions.append(
                {
                    "kind": "merge",
                    "keep_id": hit["id"],
                    "merge_ids": [ref],
                    "rationale": "same fact",
                    "evidence": cite,
                }
            )
        elif jaccard >= 0.3 and negated:
            actions.append(
                {
                    "kind": "flag",
                    "existing_id": hit["id"],
                    "candidate_id": ref,
                    "rationale": "statements contradict",
                    "evidence": cite,
                }
            )
    memories: dict[str, Json] = {}
    for item in [*(turn.brief["changed_memories"] or []), *turn.of("list_neighbors")]:
        for memory in item if isinstance(item, list) else [item]:
            if isinstance(memory, dict):
                memories.setdefault(str(memory["id"]), memory)
    ordered = sorted(
        memories.values(),
        key=lambda m: (str(m["repo"] or ""), str(m["branch"] or ""), str(m["content"])),
    )
    for a, b in combinations(ordered, 2):
        jaccard, negated = _overlap(str(a["content"]), str(b["content"]))
        cite = [f"memory:{a['id']}", f"memory:{b['id']}"]
        if {str(a["id"]), str(b["id"])} & consumed:
            continue
        if jaccard >= 0.6 and a["scope"] == b["scope"] == "branch" and a["branch"] != b["branch"]:
            for m in (a, b):
                actions.append(
                    {
                        "kind": "promote_to_learning",
                        "memory_id": m["id"],
                        "section": _SECTIONS.get(str(m["type"]), "architecture"),
                        "rationale": "holds on every branch",
                        "evidence": cite,
                    }
                )
                consumed.add(str(m["id"]))
        elif jaccard >= 0.6 and not negated:
            keep, merged = (b, a) if b["scope"] == "global" else (a, b)
            actions.append(
                {
                    "kind": "merge",
                    "keep_id": keep["id"],
                    "merge_ids": [merged["id"]],
                    "rationale": "same fact",
                    "evidence": cite,
                }
            )
            consumed.add(str(merged["id"]))
        elif jaccard >= 0.3 and negated:
            actions.append(
                {
                    "kind": "flag",
                    "existing_id": a["id"],
                    "candidate_id": b["id"],
                    "rationale": "statements contradict",
                    "evidence": cite,
                }
            )
    sessions = turn.brief["sessions"] or []
    checkpoints = [
        {
            "session_id": s["session_id"],
            "goal": "consolidate session",
            "state": "dreamt",
            "evidence": [],
        }
        for s in sessions
        if isinstance(s, dict)
    ]
    return {"checkpoints": checkpoints, "new_memories": new_memories, "actions": actions}


def agent_step(messages: list[Json]) -> list[Json] | str:
    """Tool calls for the next turn, or the final plan as text."""
    turn = _Turn(messages)
    if turn.stage == 0:
        sessions = [s for s in turn.brief["sessions"] or [] if isinstance(s, dict)]
        changed = [m for m in turn.brief["changed_memories"] or [] if isinstance(m, dict)]
        return [
            *(_call("read_session_evidence", session_id=s["session_id"]) for s in sessions),
            _call("list_open_conflicts"),
            *(_call("list_neighbors", memory_id=m["id"]) for m in changed),
        ]
    statements = _statements(turn)
    if turn.stage == 1 and statements:
        return [
            _call("search_memories", query=s["content"], repo=s["repo"], branch=s["branch"])
            for s in statements
        ]
    return json.dumps(_plan(turn))


def _sse(chunks: Iterator[Json]) -> bytes:
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
    return (body + "data: [DONE]\n\n").encode()


def chat_completion(body: Json) -> bytes:
    """The SSE body answering one chat-completions request."""
    messages = [m for m in body["messages"] or [] if isinstance(m, dict)]
    system = _text(messages[0])
    reply = (
        agent_step(messages)
        if system.startswith("You are the dream job")
        else _pipeline_reply(system, _text(messages[-1]))
    )
    prompt_tokens = len(_ENCODING.encode(json.dumps([body["messages"], body.get("tools")])))
    completion_tokens = len(_ENCODING.encode(json.dumps(reply)))

    def chunks() -> Iterator[Json]:
        if isinstance(reply, str):
            yield {"choices": [{"index": 0, "delta": {"content": reply}}]}
        else:
            for index, call in enumerate(reply):
                yield {
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": index,
                                        "id": f"call_{index}_{len(messages)}",
                                        "type": "function",
                                        "function": {
                                            "name": call["name"],
                                            "arguments": json.dumps(call["arguments"]),
                                        },
                                    }
                                ]
                            },
                        }
                    ]
                }
        yield {
            "choices": [],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        }

    return _sse(chunks())


def embeddings(body: Json) -> bytes:
    texts = body["input"]
    inputs = [str(t) for t in texts] if isinstance(texts, list) else [str(texts)]
    vectors = FakeEmbedder().embed(inputs)
    data = [{"index": i, "embedding": v} for i, v in enumerate(vectors)]
    return json.dumps({"data": data, "usage": {"prompt_tokens": 0, "total_tokens": 0}}).encode()


def handle(request: httpx.Request) -> httpx.Response:
    """httpx.MockTransport handler: the scripted model as an OpenAI-compatible API."""
    body = json.loads(request.content)
    if request.url.path.endswith("/embeddings"):
        return httpx.Response(200, content=embeddings(body))
    return httpx.Response(
        200, content=chat_completion(body), headers={"content-type": "text/event-stream"}
    )


TRANSPORT = httpx.MockTransport(handle)
