import assert from "node:assert/strict";
import { test } from "node:test";

import { MAX_OFFSET, readPaging } from "./paging.ts";

test("a page far past the end is clamped so the offset stays within the API's limit", () => {
  const paging = readPaging({ page: "99999999999999999999", size: "25" });
  assert.ok(paging.offset <= MAX_OFFSET);
  assert.equal(paging.offset, (paging.page - 1) * 25);
  assert.ok(paging.offset + 25 > MAX_OFFSET);
});

test("ordinary pages are untouched", () => {
  assert.deepEqual(readPaging({ page: "3", size: "10" }), { page: 3, size: 10, offset: 20 });
});

test("junk falls back to the first page at the default size", () => {
  assert.deepEqual(readPaging({ page: "-4", size: "7" }), { page: 1, size: 25, offset: 0 });
});
