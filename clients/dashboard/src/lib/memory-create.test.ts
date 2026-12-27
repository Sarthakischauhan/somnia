import assert from "node:assert/strict";
import { test } from "node:test";

import { buildQuickAdd, parseFilePaths, pinLabel, toggledPinned, type QuickAddForm } from "./memory-create.ts";

const NOW = new Date("2026-12-26T00:00:00Z");

function form(overrides: Partial<QuickAddForm> = {}): QuickAddForm {
  return {
    content: "Use uv for Python dependencies",
    type: "procedure",
    scope: "repo",
    repo: "somnia",
    branch: "",
    pinned: false,
    validUntil: "",
    filePaths: "",
    gitCommit: "",
    cues: "",
    avoidWhen: "",
    onFailureOnly: false,
    ...overrides,
  };
}

test("a repo-scoped procedure builds the create body", () => {
  const result = buildQuickAdd(form({ pinned: true, filePaths: "src/a.py, ./src/b.py\nsrc/a.py", gitCommit: " abc123 " }), NOW);
  assert.ok(result.ok);
  assert.deepEqual(result.body, {
    content: "Use uv for Python dependencies",
    type: "procedure",
    scope: "repo",
    repo: "somnia",
    branch: null,
    pinned: true,
    valid_until: null,
    file_paths: ["src/a.py", "src/b.py"],
    git_commit: "abc123",
    cues: [],
    avoid_when: [],
    on_failure_only: false,
    confidence: 0.85,
  });
});

test("global scope drops repo and branch, branch scope keeps the branch", () => {
  const global = buildQuickAdd(form({ scope: "global", repo: "", branch: "" }), NOW);
  assert.ok(global.ok);
  assert.equal(global.body.repo, null);
  assert.equal(global.body.branch, null);
  const branch = buildQuickAdd(form({ scope: "branch", branch: "main" }), NOW);
  assert.ok(branch.ok);
  assert.equal(branch.body.branch, "main");
});

test("scope and location mismatches are rejected", () => {
  assert.equal(buildQuickAdd(form({ content: "  " }), NOW).ok, false);
  assert.equal(buildQuickAdd(form({ type: "rumor" }), NOW).ok, false);
  assert.equal(buildQuickAdd(form({ repo: "" }), NOW).ok, false);
  assert.equal(buildQuickAdd(form({ scope: "global", repo: "somnia" }), NOW).ok, false);
  assert.equal(buildQuickAdd(form({ scope: "branch" }), NOW).ok, false);
  assert.equal(buildQuickAdd(form({ branch: "main" }), NOW).ok, false);
});

test("expiry must be a future date and is sent as ISO", () => {
  const future = buildQuickAdd(form({ validUntil: "2027-01-01T00:00" }), NOW);
  assert.ok(future.ok);
  assert.equal(future.body.valid_until, new Date("2027-01-01T00:00").toISOString());
  assert.equal(buildQuickAdd(form({ validUntil: "2020-01-01T00:00" }), NOW).ok, false);
  assert.equal(buildQuickAdd(form({ validUntil: "not a date" }), NOW).ok, false);
});

test("file paths are trimmed, de-duplicated, and blank entries dropped", () => {
  assert.deepEqual(parseFilePaths(" a.py ,,\n b.py, a.py "), ["a.py", "b.py"]);
  assert.deepEqual(parseFilePaths(""), []);
});

test("pin toggle flips the stored value and labels the action", () => {
  assert.equal(toggledPinned(false), true);
  assert.equal(toggledPinned(true), false);
  assert.equal(pinLabel(false), "Pin");
  assert.equal(pinLabel(true), "Unpin");
});


test("cues, avoidWhen, and onFailureOnly are parsed and forwarded", () => {
  const result = buildQuickAdd(
    form({
      cues: "pytest failure, ImportError\npytest failure",
      avoidWhen: "inside docker, CI only",
      onFailureOnly: true,
    }),
    NOW,
  );
  assert.ok(result.ok);
  assert.deepEqual(result.body.cues, ["pytest failure", "ImportError"]);
  assert.deepEqual(result.body.avoid_when, ["inside docker", "CI only"]);
  assert.equal(result.body.on_failure_only, true);
});
