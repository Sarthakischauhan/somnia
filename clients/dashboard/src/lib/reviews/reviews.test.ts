import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";

import { safeLocalRedirect } from "../auth-redirect.ts";
import { reviewActions } from "./actions.ts";
import { highlightLine } from "./colors.ts";
import { parseFinding, parseOverview } from "./findings.ts";
import { GitHubClient, GitHubError, type GitHubFileEntry } from "./github.ts";
import { parsePatchRows } from "./patch.ts";
import { fetchPullDetail, fetchQueueData } from "./service.ts";
import { narrowSections, pullPath } from "./text.ts";
import type { RawActor, RawComment, RawPullRequest, RawReview, RawReviewThread } from "./types.ts";

interface MockPull extends RawPullRequest {
  repo: string;
  diffs: GitHubFileEntry[];
}

function makeActor(login: string, type = "User"): RawActor {
  return { login, avatarUrl: "", __typename: type };
}

function makeSha(seed: number): string {
  return (seed.toString(16) + "c41e7").repeat(8).slice(0, 40);
}

function makeMockPulls(): MockPull[] {
  const now = new Date().toISOString();
  const recent = new Date(Date.now() - 3600_000).toISOString();
  const sha412 = makeSha(412);
  const sha409 = makeSha(409);
  const sha226 = makeSha(226);

  const findingBody = [
    "**A second partial refund is silently skipped**",
    '<img src="/chips/high.svg" alt="High"> <img src="/chips/reproduced.svg" alt="Reproduced"> <kbd>gpt-5.4-mini</kbd>',
    "Build the default key from the amount and prior refunds.",
  ].join("\n\n");

  const overviewBody = [
    `<!-- garmrr:${sha412}:0 --><!-- garmrr-complete -->`,
    "## 🐾 1 open bug to fix before merging",
    "",
    "<!-- garmrr-about -->",
    "A refund now carries a key so repeated requests return the first receipt.",
    "<!-- /garmrr-about -->",
  ].join("\n");

  const findingComment: RawComment = {
    id: "C_101",
    databaseId: 101,
    author: makeActor("garmrr", "Bot"),
    body: findingBody,
    bodyHTML: `<p>${findingBody}</p>`,
    createdAt: recent,
    url: "https://github.com/kennel/harbor/pull/412#discussion_r101",
  };

  const findingThread: RawReviewThread = {
    id: "T_101",
    isResolved: false,
    isOutdated: false,
    path: "payments/refunds.py",
    line: 26,
    startLine: null,
    originalLine: 26,
    diffSide: "RIGHT",
    subjectType: "LINE",
    viewerCanResolve: true,
    viewerCanUnresolve: false,
    viewerCanReply: true,
    comments: { nodes: [findingComment] },
  };

  const approvedReview: RawReview = {
    id: "R_201",
    author: makeActor("maya-lindqvist"),
    state: "APPROVED",
    commit: { oid: sha226 },
    submittedAt: recent,
    bodyHTML: "<p>Looks great.</p>",
    url: "https://github.com/kennel/lantern/pull/226#pullrequestreview-201",
  };

  return [
    {
      repo: "kennel/harbor",
      id: "PR_412",
      number: 412,
      title: "Make refunds idempotent and cap them at the charge",
      url: "https://github.com/kennel/harbor/pull/412",
      isDraft: false,
      state: "OPEN",
      createdAt: recent,
      updatedAt: now,
      mergedAt: null,
      additions: 14,
      deletions: 4,
      changedFiles: 1,
      headRefOid: sha412,
      headRefName: "idempotent-refunds",
      baseRefName: "main",
      viewerDidAuthor: false,
      reviewDecision: "REVIEW_REQUIRED",
      mergeable: "MERGEABLE",
      mergeStateStatus: "BLOCKED",
      bodyHTML: "<p>Idempotent refunds.</p>",
      author: makeActor("maya-lindqvist"),
      reviewRequests: { nodes: [{ requestedReviewer: makeActor("robin") }] },
      reviews: { nodes: [] },
      latestReviews: { nodes: [] },
      opinions: { nodes: [] },
      viewerLatestReview: null,
      viewerLatestReviewRequest: { id: "RR_1" },
      statusCheckRollup: {
        contexts: { checkRunCountsByState: [{ state: "SUCCESS", count: 4 }], statusContextCountsByState: [] },
      },
      checks: {
        contexts: {
          nodes: [
            { __typename: "CheckRun", name: "unit", conclusion: "SUCCESS", status: "COMPLETED", detailsUrl: "https://github.com/" },
          ],
        },
      },
      comments: {
        nodes: [
          {
            id: "C_100",
            databaseId: 100,
            author: makeActor("garmrr", "Bot"),
            body: overviewBody,
            bodyHTML: `<p>${overviewBody}</p>`,
            createdAt: recent,
            url: "https://github.com/kennel/harbor/pull/412#issuecomment-100",
          },
        ],
      },
      reviewThreads: { nodes: [findingThread] },
      files: { nodes: [{ path: "payments/refunds.py", viewerViewedState: "UNVIEWED" }] },
      diffs: [
        {
          filename: "payments/refunds.py",
          status: "modified",
          additions: 14,
          deletions: 4,
          patch: "@@ -20,2 +20,3 @@ def refund(charge, amount):\n-    return gateway.refund(charge.id, amount)\n+    return gateway.refund(charge.id, amount, key=key)",
        },
      ],
    },
    {
      repo: "kennel/harbor",
      id: "PR_409",
      number: 409,
      title: "Show the settlement date on invoices",
      url: "https://github.com/kennel/harbor/pull/409",
      isDraft: false,
      state: "OPEN",
      createdAt: recent,
      updatedAt: recent,
      mergedAt: null,
      additions: 10,
      deletions: 2,
      changedFiles: 1,
      headRefOid: sha409,
      headRefName: "invoice-settlement-date",
      baseRefName: "main",
      viewerDidAuthor: true,
      reviewDecision: null,
      mergeable: "MERGEABLE",
      mergeStateStatus: "UNSTABLE",
      bodyHTML: "<p>Show settlement date.</p>",
      author: makeActor("robin"),
      reviewRequests: { nodes: [{ requestedReviewer: makeActor("maya-lindqvist") }] },
      reviews: { nodes: [] },
      latestReviews: { nodes: [] },
      opinions: { nodes: [] },
      viewerLatestReview: null,
      viewerLatestReviewRequest: null,
      statusCheckRollup: {
        contexts: { checkRunCountsByState: [{ state: "FAILURE", count: 1 }], statusContextCountsByState: [] },
      },
      checks: { contexts: { nodes: [] } },
      comments: { nodes: [] },
      reviewThreads: { nodes: [] },
      files: { nodes: [] },
      diffs: [],
    },
    {
      repo: "kennel/lantern",
      id: "PR_226",
      number: 226,
      title: "Load the map only when it is on screen",
      url: "https://github.com/kennel/lantern/pull/226",
      isDraft: false,
      state: "OPEN",
      createdAt: recent,
      updatedAt: recent,
      mergedAt: null,
      additions: 8,
      deletions: 12,
      changedFiles: 1,
      headRefOid: sha226,
      headRefName: "lazy-map",
      baseRefName: "main",
      viewerDidAuthor: true,
      reviewDecision: "APPROVED",
      mergeable: "MERGEABLE",
      mergeStateStatus: "CLEAN",
      bodyHTML: "<p>Lazy map loading.</p>",
      author: makeActor("robin"),
      reviewRequests: { nodes: [] },
      reviews: { nodes: [approvedReview] },
      latestReviews: { nodes: [approvedReview] },
      opinions: { nodes: [approvedReview] },
      viewerLatestReview: null,
      viewerLatestReviewRequest: null,
      statusCheckRollup: {
        contexts: { checkRunCountsByState: [{ state: "SUCCESS", count: 3 }], statusContextCountsByState: [] },
      },
      checks: { contexts: { nodes: [] } },
      comments: { nodes: [] },
      reviewThreads: { nodes: [] },
      files: { nodes: [] },
      diffs: [],
    },
  ];
}

async function startMockGitHubServer(options: { installationsForbidden?: boolean } = {}) {
  const pulls = makeMockPulls();
  const viewer = makeActor("robin");
  const repos = [...new Set(pulls.map((p) => p.repo))];
  let seq = 500;

  const viewPull = (pr: MockPull): RawPullRequest => ({
    ...pr,
    reviewThreads: {
      nodes: (pr.reviewThreads?.nodes ?? []).map((t) => ({
        ...t,
        first: { nodes: (t.comments?.nodes ?? []).slice(0, 1) },
        last: { nodes: (t.comments?.nodes ?? []).slice(-1) },
      })),
    },
  });

  const server = http.createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk as Buffer);
    const rawBody = Buffer.concat(chunks).toString("utf8");
    const body = rawBody ? (JSON.parse(rawBody) as Record<string, unknown>) : null;
    const url = new URL(req.url ?? "/", "http://127.0.0.1");

    const send = (status: number, payload: unknown) => {
      res.writeHead(status, { "Content-Type": "application/json" });
      res.end(JSON.stringify(payload));
    };

    if (req.headers.authorization !== "Bearer test-token") {
      return send(401, { message: "Bad credentials" });
    }

    if (url.pathname === "/user/installations") {
      if (options.installationsForbidden) return send(403, { message: "Forbidden" });
      return send(200, { installations: [{ id: 1 }] });
    }
    if (url.pathname === "/user/installations/1/repositories") {
      return send(200, {
        repositories: repos.map((name) => ({ node_id: name, full_name: name, pushed_at: "2026-12-27T00:00:00Z" })),
      });
    }
    if (url.pathname === "/user/repos") {
      return send(
        200,
        repos.map((name) => ({ node_id: name, full_name: name, pushed_at: "2026-12-27T00:00:00Z" })),
      );
    }

    if (url.pathname === "/graphql" && body) {
      const query = String(body.query ?? "");
      const vars = (body.variables ?? {}) as Record<string, unknown>;
      const op = /^(?:query|mutation) (\w+)/.exec(query)?.[1];
      if (op === "Queue") {
        const ids = (vars.ids ?? []) as string[];
        return send(200, {
          data: {
            viewer,
            nodes: ids.map((id) => {
              const own = pulls.filter((p) => p.repo === id).map(viewPull);
              const open = own.filter((p) => p.state === "OPEN");
              return { nameWithOwner: id, open: { totalCount: open.length, nodes: open }, merged: { nodes: [] } };
            }),
          },
        });
      }
      if (op === "Pull") {
        const repo = `${vars.owner}/${vars.name}`;
        const pr = pulls.find((p) => p.repo === repo && p.number === Number(vars.number));
        return send(200, {
          data: {
            viewer,
            repository: pr
              ? {
                  nameWithOwner: pr.repo,
                  viewerPermission: "WRITE",
                  viewerDefaultMergeMethod: "SQUASH",
                  pullRequest: viewPull(pr),
                }
              : null,
          },
        });
      }
      if (op === "Resolve" || op === "Unresolve") {
        const thread = pulls.flatMap((p) => p.reviewThreads?.nodes ?? []).find((t) => t.id === vars.id);
        if (thread) thread.isResolved = op === "Resolve";
        return send(200, { data: { [op]: { thread: { isResolved: op === "Resolve" } } } });
      }
      if (op === "Viewed" || op === "Unviewed") {
        const pr = pulls.find((p) => p.id === vars.id);
        const file = pr?.files?.nodes.find((f) => f.path === vars.path);
        if (file) file.viewerViewedState = op === "Viewed" ? "VIEWED" : "UNVIEWED";
        return send(200, { data: { [op]: {} } });
      }
    }

    const match = /^\/repos\/([^/]+\/[^/]+)\/(pulls|issues)\/(\d+)(?:\/(\w+))?(?:\/(\d+)\/replies)?$/.exec(
      url.pathname,
    );
    if (match) {
      const [, repo, kind, num, action, commentId] = match;
      const pr = pulls.find((p) => p.repo === repo && p.number === Number(num));
      if (!pr) return send(404, { message: "Not Found" });
      if (req.method === "GET") {
        if (action === "files") return send(200, url.searchParams.get("page") === "1" ? pr.diffs : []);
        return send(200, { head: { sha: pr.headRefOid } });
      }
      if (action === "reviews" && body) {
        const stateMap: Record<string, string> = {
          APPROVE: "APPROVED",
          REQUEST_CHANGES: "CHANGES_REQUESTED",
          COMMENT: "COMMENTED",
        };
        const state = stateMap[String(body.event)] ?? "COMMENTED";
        const made: RawReview = {
          id: `R_${++seq}`,
          author: viewer,
          state,
          commit: { oid: String(body.commit_id) },
          submittedAt: new Date().toISOString(),
          bodyHTML: body.body ? `<p>${String(body.body)}</p>` : "",
          url: "https://github.com/#review",
        };
        pr.reviews?.nodes.push(made);
        pr.latestReviews.nodes = [...pr.latestReviews.nodes.filter((r) => r.author?.login !== viewer.login), made];
        if (state !== "COMMENTED") {
          pr.opinions.nodes = [...pr.opinions.nodes.filter((r) => r.author?.login !== viewer.login), made];
          pr.reviewDecision = state;
        }
        const inlineComments = (body.comments ?? []) as Array<{
          path: string;
          line: number;
          side: "LEFT" | "RIGHT";
          body: string;
        }>;
        for (const inline of inlineComments) {
          pr.reviewThreads?.nodes.push({
            id: `T_${++seq}`,
            isResolved: false,
            isOutdated: false,
            path: inline.path,
            line: inline.line,
            startLine: null,
            originalLine: inline.line,
            diffSide: inline.side,
            subjectType: "LINE",
            viewerCanResolve: true,
            viewerCanUnresolve: false,
            viewerCanReply: true,
            comments: {
              nodes: [
                {
                  id: `C_${seq}`,
                  databaseId: seq,
                  author: viewer,
                  body: inline.body,
                  bodyHTML: `<p>${inline.body}</p>`,
                  createdAt: new Date().toISOString(),
                  url: `https://github.com/#comment-${seq}`,
                },
              ],
            },
          });
        }
        return send(200, { id: seq });
      }
      if (commentId && body) {
        const thread = pr.reviewThreads?.nodes.find((t) => t.comments?.nodes[0]?.databaseId === Number(commentId));
        thread?.comments?.nodes.push({
          id: `C_${++seq}`,
          databaseId: seq,
          author: viewer,
          body: String(body.body),
          bodyHTML: `<p>${String(body.body)}</p>`,
          createdAt: new Date().toISOString(),
          url: `https://github.com/#comment-${seq}`,
        });
        return send(200, { id: seq });
      }
      if (kind === "issues" && action === "comments" && body) {
        pr.comments?.nodes.push({
          id: `C_${++seq}`,
          databaseId: seq,
          author: viewer,
          body: String(body.body),
          bodyHTML: `<p>${String(body.body)}</p>`,
          createdAt: new Date().toISOString(),
          url: `https://github.com/#comment-${seq}`,
        });
        return send(200, { id: seq });
      }
    }

    return send(404, { message: "Not Found" });
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  return {
    url: `http://127.0.0.1:${port}`,
    close: () => new Promise<void>((resolve, reject) => server.close((err) => (err ? reject(err) : resolve()))),
  };
}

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

test("GitHubClient fetches queue via mock server and falls back to /user/repos when installations are forbidden", async () => {
  const mock = await startMockGitHubServer({ installationsForbidden: true });
  try {
    const client = new GitHubClient("test-token", { root: mock.url });
    const queue = await fetchQueueData(client);

    assert.equal(queue.viewer.login, "robin");
    assert.deepEqual(queue.repositories.sort(), ["kennel/harbor", "kennel/lantern"]);

    const byId = new Map(queue.sections.map((s) => [s.id, s.pulls]));
    assert.equal(byId.get("review")?.[0]?.number, 412);
    assert.equal(byId.get("returned")?.[0]?.number, 409);
    assert.equal(byId.get("ready")?.[0]?.number, 226);

    const filtered = narrowSections(queue.sections, "refunds", "kennel/harbor");
    const matched = filtered.flatMap((s) => s.pulls);
    assert.equal(matched.length, 1);
    assert.equal(matched[0].number, 412);
    assert.equal(pullPath(matched[0], "files"), "/reviews/kennel/harbor/pull/412/files");
  } finally {
    await mock.close();
  }
});

test("pull detail and actions execute over HTTP against mock GitHub server with stale-head guard", async () => {
  const mock = await startMockGitHubServer();
  try {
    const client = new GitHubClient("test-token", { root: mock.url });
    const detail = await fetchPullDetail(client, "kennel/harbor", 412);
    assert.equal(detail.number, 412);
    assert.equal(detail.diffs.length, 1);
    assert.equal(detail.threads.filter((t) => t.finding && !t.resolved).length, 1);

    await assert.rejects(
      () =>
        reviewActions.reviews(client, "kennel/harbor", 412, {
          event: "APPROVE",
          body: "",
          head: "0".repeat(40),
          comments: [],
        }),
      (err: unknown) => err instanceof GitHubError && err.status === 409,
    );

    await reviewActions.reviews(client, "kennel/harbor", 412, {
      event: "APPROVE",
      body: "Looks good after fix",
      head: detail.head,
      comments: [{ path: "payments/refunds.py", line: 26, side: "RIGHT", body: "Add a test for partial refunds" }],
    });

    const targetThread = detail.threads[0];
    await reviewActions.replies(client, "kennel/harbor", 412, {
      comment: targetThread.comments[0].id,
      body: "Good catch, fixing now",
    });
    await reviewActions.threads(client, "kennel/harbor", 412, {
      id: targetThread.id,
      resolved: true,
    });
    await reviewActions.viewed(client, "kennel/harbor", 412, {
      id: detail.id,
      path: "payments/refunds.py",
      viewed: true,
    });

    const updated = await fetchPullDetail(client, "kennel/harbor", 412);
    assert.equal(updated.approval.state, "approved");
    assert.equal(updated.threads.find((t) => t.id === targetThread.id)?.resolved, true);
    assert.equal(updated.diffs.find((f) => f.path === "payments/refunds.py")?.viewed, true);
    assert.equal(updated.threads.length, detail.threads.length + 1);
  } finally {
    await mock.close();
  }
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

test("safeLocalRedirect blocks backslash, protocol-relative, off-site, CRLF, and auth loop redirects", () => {
  const origin = "https://somnia.example.com";
  for (const bad of [
    null,
    "",
    "/\\evil.com",
    "\\/evil.com",
    "//evil.com",
    "https://evil.com/reviews",
    "/reviews\r\nSet-Cookie: bad=1",
    "/auth/callback",
    "/auth/error",
    "/auth",
  ]) {
    assert.equal(safeLocalRedirect(bad, origin, { fallback: "/memories" }), "/memories");
  }

  assert.equal(safeLocalRedirect("/reviews", origin, { fallback: "/memories" }), "/reviews");
  assert.equal(
    safeLocalRedirect("/reviews/kennel/harbor/pull/412?tab=files", origin, {
      fallback: "/reviews",
      requiredPrefix: "/reviews",
    }),
    "/reviews/kennel/harbor/pull/412?tab=files",
  );
  assert.equal(
    safeLocalRedirect("/reviews-evil", origin, { fallback: "/reviews", requiredPrefix: "/reviews" }),
    "/reviews",
  );
});
