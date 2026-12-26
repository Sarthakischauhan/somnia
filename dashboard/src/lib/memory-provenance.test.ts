import assert from "node:assert/strict";
import { test } from "node:test";

import {
  canVerify,
  expiryState,
  fileName,
  matchesFlags,
  readFlags,
  shortCommit,
  slicePage,
  stalenessRepo,
} from "./memory-provenance.ts";

test("pinned and stale flags are read from the query string", () => {
  assert.deepEqual(readFlags({}), { pinned: false, stale: false });
  assert.deepEqual(readFlags({ pinned: "true", stale: ["true", "false"] }), { pinned: true, stale: true });
  assert.deepEqual(readFlags({ stale: "yes" }), { pinned: false, stale: false });
});

test("flag matching keeps only pinned and only stale rows when asked", () => {
  const plain = { pinned: false, stale_at: null };
  const pinned = { pinned: true, stale_at: null };
  const stale = { pinned: false, stale_at: "2026-12-01T00:00:00Z" };
  const both = { pinned: true, stale_at: "2026-12-01T00:00:00Z" };
  assert.equal(matchesFlags(plain, { pinned: false, stale: false }), true);
  assert.equal(matchesFlags(plain, { pinned: true, stale: false }), false);
  assert.equal(matchesFlags(pinned, { pinned: true, stale: false }), true);
  assert.equal(matchesFlags(pinned, { pinned: false, stale: true }), false);
  assert.equal(matchesFlags(stale, { pinned: false, stale: true }), true);
  assert.equal(matchesFlags(both, { pinned: true, stale: true }), true);
  assert.equal(matchesFlags(stale, { pinned: true, stale: true }), false);
});

test("a dashboard-filtered list is paged by offset and size", () => {
  assert.deepEqual(slicePage([1, 2, 3, 4, 5], 2, 2), [3, 4]);
  assert.deepEqual(slicePage([1, 2], 4, 2), []);
});

test("provenance chips shorten commits and show the file name", () => {
  assert.equal(shortCommit("0123456789abcdef"), "0123456");
  assert.equal(shortCommit("abc"), "abc");
  assert.equal(fileName("src/somnia/memory/links.py"), "links.py");
  assert.equal(fileName("README.md"), "README.md");
});

test("expiry badge distinguishes none, upcoming, and expired", () => {
  const now = new Date("2026-12-26T00:00:00Z");
  assert.equal(expiryState(null, now), "none");
  assert.equal(expiryState("2027-01-01T00:00:00Z", now), "active");
  assert.equal(expiryState("2026-12-25T00:00:00Z", now), "expired");
  assert.equal(expiryState("2026-12-26T00:00:00Z", now), "expired");
});

test("verify uses the memory repo, or a placeholder for global memories", () => {
  assert.equal(stalenessRepo("somnia"), "somnia");
  assert.equal(stalenessRepo(null), "global");
  assert.equal(canVerify({ archived_at: null, superseded_by: null }), true);
  assert.equal(canVerify({ archived_at: "2026-12-01T00:00:00Z", superseded_by: null }), false);
  assert.equal(canVerify({ archived_at: null, superseded_by: "other" }), false);
});
