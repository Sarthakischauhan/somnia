import assert from "node:assert/strict";
import { test } from "node:test";

import { reviewActions } from "./actions.ts";
import { highlightLine } from "./colors.ts";
import { parseFinding, parseOverview } from "./findings.ts";
import { GitHubError } from "./github.ts";
import { parsePatchRows } from "./patch.ts";
import { SampleGitHub } from "./sample.ts";
import { fetchPullDetail, fetchQueueData } from "./service.ts";
import { narrowSections, pullPath } from "./text.ts";

test("parseOverview and parseFinding read garmrr comments and severity chips", () => {
  const overview = parseOverview(
    [
      {
        author: { login: "garmrr" },
        url: "https://github.com/o/r/pull/1#issuecomment-1",
        body: "<!-- garmrr:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:0 -->\n## 🐾 2 open bugs to fix before merging\n\n<!-- garmrr-about -->\nSummary line.\n<!-- /garmrr-about -->",
      },
    ],
    "garmrr",
  );
  assert.ok(overview);
  assert.equal(overview.verdict, "block");
  assert.equal(overview.about, "Summary line.");

  const finding = parseFinding(
    {
      author: { login: "garmrr" },
      url: "https://github.com/o/r/pull/1#discussion_r1",
      body: [
        "**Double refund allowed**",
        '<img src="/chips/high.svg" alt="High"> <img src="/chips/reproduced.svg" alt="Reproduced"> <kbd>security profile</kbd> <kbd>gpt-5.4-mini</kbd>',
        "Details here.",
      ].join("\n\n"),
    },
    "garmrr",
  );
  assert.ok(finding);
  assert.equal(finding.title, "Double refund allowed");
  assert.equal(finding.severity, "high");
  assert.equal(finding.reproduced, true);
  assert.equal(finding.tested, false);
  assert.equal(finding.profile, "security");
  assert.equal(finding.model, "gpt-5.4-mini");
});

test("sample queue places PRs into expected sections and filters by search and repo", async () => {
  const sample = new SampleGitHub();
  const queue = await fetchQueueData(sample, {
    sample: true,
    liveStatus: (repo, number) => sample.liveStatus(repo, number),
  });

  assert.equal(queue.viewer.login, "robin");
  assert.equal(queue.sample, true);
  assert.deepEqual(queue.repositories.sort(), ["kennel/harbor", "kennel/lantern"]);

  const byId = new Map(queue.sections.map((s) => [s.id, s.pulls]));
  assert.ok((byId.get("review")?.length ?? 0) >= 2);
  assert.equal(byId.get("returned")?.[0]?.number, 409);
  assert.equal(byId.get("ready")?.[0]?.number, 226);
  assert.equal(byId.get("drafts")?.[0]?.number, 401);
  assert.equal(byId.get("merged")?.length, 2);

  const filtered = narrowSections(queue.sections, "refunds", "kennel/harbor");
  const matched = filtered.flatMap((s) => s.pulls);
  assert.equal(matched.length, 1);
  assert.equal(matched[0].number, 412);
  assert.equal(pullPath(matched[0], "files"), "/reviews/kennel/harbor/pull/412/files");
});

test("pull detail and actions support review, reply, resolve, viewed, and stale-head protection", async () => {
  const sample = new SampleGitHub();
  const detail = await fetchPullDetail(sample, "kennel/harbor", 412, { sample: true });
  assert.equal(detail.number, 412);
  assert.equal(detail.diffs.length, 3);
  assert.equal(detail.threads.filter((t) => t.finding && !t.resolved).length, 2);

  await assert.rejects(
    () =>
      reviewActions.reviews(sample, "kennel/harbor", 412, {
        event: "APPROVE",
        body: "",
        head: "0".repeat(40),
        comments: [],
      }),
    (err: unknown) => err instanceof GitHubError && err.status === 409,
  );

  await reviewActions.reviews(sample, "kennel/harbor", 412, {
    event: "APPROVE",
    body: "Looks good after fix",
    head: detail.head,
    comments: [{ path: "payments/refunds.py", line: 26, side: "RIGHT", body: "Add a test for partial refunds" }],
  });

  const targetThread = detail.threads[0];
  await reviewActions.replies(sample, "kennel/harbor", 412, {
    comment: targetThread.comments[0].id,
    body: "Good catch, fixing now",
  });
  await reviewActions.threads(sample, "kennel/harbor", 412, {
    id: targetThread.id,
    resolved: true,
  });
  await reviewActions.viewed(sample, "kennel/harbor", 412, {
    id: detail.id,
    path: "payments/refunds.py",
    viewed: true,
  });

  const updated = await fetchPullDetail(sample, "kennel/harbor", 412, { sample: true });
  assert.equal(updated.approval.state, "approved");
  assert.equal(updated.threads.find((t) => t.id === targetThread.id)?.resolved, true);
  assert.equal(updated.diffs.find((f) => f.path === "payments/refunds.py")?.viewed, true);
  assert.equal(updated.threads.length, detail.threads.length + 1);
});

test("parsePatchRows and highlightLine parse unified diffs accurately", () => {
  const rows = parsePatchRows("@@ -10,2 +10,3 @@ def foo():\n x = 1\n-return x\n+return x + 2");
  assert.equal(rows.length, 4);
  assert.equal(rows[0].kind, "hunk");
  assert.equal(rows[1].kind, "same");
  assert.equal(rows[2].kind, "removed");
  assert.equal(rows[3].kind, "added");
  if (rows[3].kind === "added") {
    assert.equal(rows[3].after, 11);
    assert.equal(rows[3].side, "RIGHT");
  }

  const tokens = highlightLine('return "ok" # done', "app.py");
  assert.ok(tokens.some(([kind, value]) => kind === "word" && value === "return"));
  assert.ok(tokens.some(([kind, value]) => kind === "string" && value === '"ok"'));
  assert.ok(tokens.some(([kind]) => kind === "remark"));
});
