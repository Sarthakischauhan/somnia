import assert from "node:assert/strict";
import { test } from "node:test";

import type { ConflictView, Memory } from "./api/types.ts";
import { conflictContext, coexistLinks, linkLabel } from "./memory-links.ts";

function memory(id: string, content = id): Memory {
  return {
    id,
    content,
    type: "fact",
    scope: "repo",
    repo: "somnia",
    branch: null,
    confidence: 0.8,
    use_count: 0,
    last_used_at: null,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    archived_at: null,
    superseded_by: null,
    source_session_ids: [],
    pinned: false,
    valid_from: "2026-12-01T00:00:00Z",
    valid_until: null,
    file_paths: [],
    git_commit: null,
    verified_at: null,
    stale_at: null,
    stale_reason: null,
  };
}

function view(
  id: string,
  existing: string,
  candidate: string,
  outcome: ConflictView["conflict"]["outcome"],
  status: ConflictView["conflict"]["status"] = "open",
): ConflictView {
  return {
    existing: memory(existing),
    candidate: memory(candidate),
    conflict: {
      id,
      existing_memory_id: existing,
      candidate_memory_id: candidate,
      outcome,
      status,
      rationale: outcome + " rationale",
      repo: "somnia",
      resolution: null,
      resolved_at: null,
      session_id: null,
      created_at: "2026-12-01T00:00:00Z",
    },
  };
}

test("coexist links return the other side, from either position", () => {
  const views = [
    view("c1", "a", "b", "coexist"),
    view("c2", "c", "a", "coexist", "resolved"),
    view("c3", "a", "d", "flagged"),
    view("c4", "x", "y", "coexist"),
  ];
  const linked = coexistLinks("a", views);
  assert.deepEqual(
    linked.map((link) => link.memory.id),
    ["b", "c"],
  );
  assert.equal(linkLabel(linked[0]), "coexists");
  assert.equal(linkLabel(linked[1]), "coexists · resolved");
});

test("a neighbour linked twice appears once, and a self link is ignored", () => {
  const views = [view("c1", "a", "b", "coexist"), view("c2", "b", "a", "coexist"), view("c3", "a", "a", "coexist")];
  assert.deepEqual(
    coexistLinks("a", views).map((link) => link.memory.id),
    ["b"],
  );
});

test("conflict context lists flagged disputes and their rationale", () => {
  const views = [view("c1", "a", "b", "coexist"), view("c2", "z", "a", "flagged")];
  const disputes = conflictContext("a", views);
  assert.equal(disputes.length, 1);
  assert.equal(disputes[0].memory.id, "z");
  assert.equal(disputes[0].rationale, "flagged rationale");
  assert.equal(linkLabel(disputes[0]), "disputed · open");
  assert.deepEqual(conflictContext("missing", views), []);
});
