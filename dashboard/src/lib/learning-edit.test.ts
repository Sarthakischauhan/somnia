import assert from "node:assert/strict";
import { test } from "node:test";

import { learningPatchBody } from "./learning-edit.ts";

const original = { content: "use uv", section: "conventions" } as const;

test("saving unchanged wording and section sends nothing that pins", () => {
  assert.deepEqual(learningPatchBody(original, { content: "use uv", section: "conventions" }), {});
});

test("changing only the wording does not send the section", () => {
  assert.deepEqual(learningPatchBody(original, { content: "use uv everywhere", section: "conventions" }), {
    content: "use uv everywhere",
  });
});

test("a changed section is sent, which pins it", () => {
  assert.deepEqual(learningPatchBody(original, { content: "use uv", section: "pitfalls" }), {
    section: "pitfalls",
  });
});

test("unpinning sends section_pinned false and no section", () => {
  assert.deepEqual(
    learningPatchBody(original, { content: "use uv", section: "pitfalls", unpin: true }),
    { section_pinned: false },
  );
});

test("blank wording is rejected", () => {
  assert.throws(() => learningPatchBody(original, { content: "   ", section: "conventions" }));
});
