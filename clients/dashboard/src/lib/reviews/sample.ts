import {
  GitHubError,
  type GitHubFileEntry,
  type GitHubPullResponse,
  type GitHubQueueResponse,
  type GitHubRepoRef,
  type GitHubReviewPayload,
  type GitHubTransport,
} from "./github.ts";
import type {
  LiveReviewStatus,
  RawActor,
  RawComment,
  RawPullRequest,
  RawReview,
  RawReviewThread,
} from "./types.ts";

interface SamplePull extends RawPullRequest {
  repo: string;
  diffs: GitHubFileEntry[];
}

const CHIPS = "https://raw.githubusercontent.com/Sarthakischauhan/garmrr/main/assets/chips/";

function minutesAgo(minutes: number): string {
  return new Date(Date.now() - minutes * 60_000).toISOString();
}

function actor(login: string, type = "User"): RawActor {
  return { login, avatarUrl: "", __typename: type };
}

function escapeInline(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
}

function toHtml(text: string): string {
  return text
    .split("\n\n")
    .map((part) => (part.startsWith("<img") ? `<p>${part}</p>` : `<p>${escapeInline(part)}</p>`))
    .join("");
}

function sha(seed: number): string {
  return (seed.toString(16) + "c41e7").repeat(8).slice(0, 40);
}

function makeFile(filename: string, patch: string, status = "modified"): GitHubFileEntry {
  const lines = patch.split("\n");
  return {
    filename,
    status,
    patch,
    additions: lines.filter((r) => r.startsWith("+")).length,
    deletions: lines.filter((r) => r.startsWith("-")).length,
  };
}

function smallFile(filename: string, plus: number, minus: number): GitHubFileEntry {
  const lines = [
    `@@ -1,${minus} +1,${plus} @@`,
    ...Array.from({ length: minus }, (_, i) => `-old line ${i + 1}`),
    ...Array.from({ length: plus }, (_, i) => `+new line ${i + 1}`),
  ].join("\n");
  return makeFile(filename, lines);
}

function buildSamplePulls(): SamplePull[] {
  let last = 100;
  const comment = (login: string, body: string, minutes: number, type = "User"): RawComment => {
    const id = ++last;
    return {
      id: `C_${id}`,
      databaseId: id,
      author: actor(login, type),
      body,
      bodyHTML: toHtml(body),
      createdAt: minutesAgo(minutes),
      url: `https://github.com/#comment-${id}`,
    };
  };
  const finding = (severity: "high" | "medium", title: string, text: string, proof = false) =>
    [
      `**${title}**`,
      [
        `<img src="${CHIPS}${severity}.svg" alt="${severity === "high" ? "High" : "Medium"}" height="20">`,
        proof ? `<img src="${CHIPS}reproduced.svg" alt="Reproduced" height="20">` : "",
        "<kbd>gpt-5.4-mini</kbd>",
      ]
        .filter(Boolean)
        .join(" "),
      text,
    ].join("\n\n");

  const thread = (
    path: string,
    line: number,
    comments: RawComment[],
    more: Partial<RawReviewThread> = {},
  ): RawReviewThread => ({
    id: `T_${++last}`,
    isResolved: false,
    isOutdated: false,
    path,
    line,
    startLine: null,
    originalLine: line,
    diffSide: "RIGHT",
    subjectType: "LINE",
    viewerCanResolve: true,
    viewerCanUnresolve: false,
    viewerCanReply: true,
    comments: { nodes: comments },
    ...more,
  });

  const review = (
    login: string,
    state: string,
    oid: string,
    minutes: number,
    body = "",
  ): RawReview => ({
    id: `R_${++last}`,
    author: actor(login, login === "garmrr" ? "Bot" : "User"),
    state,
    commit: { oid },
    submittedAt: minutesAgo(minutes),
    bodyHTML: body ? toHtml(body) : "",
    url: `https://github.com/#review-${last}`,
  });

  const overview = (head: string, headline: string, about: string, minutes: number) =>
    comment(
      "garmrr",
      `<!-- garmrr:${head}:0 --><!-- garmrr-complete -->\n## 🐾 ${headline}\n\n<!-- garmrr-about -->\n${about}\n<!-- /garmrr-about -->`,
      minutes,
      "Bot",
    );

  const pull = (
    repo: string,
    number: number,
    title: string,
    authorLogin: string,
    minutes: number,
    opts: {
      files?: GitHubFileEntry[];
      passed?: number;
      failed?: number;
      running?: number;
      asked?: string[];
      reviews?: RawReview[];
      threads?: RawReviewThread[];
      comments?: RawComment[];
      body?: string;
      reviewDecision?: string | null;
      mergeStateStatus?: string;
      isDraft?: boolean;
      state?: string;
      mergedAt?: string | null;
    } = {},
  ): SamplePull => {
    const files = opts.files ?? [];
    const passed = opts.passed ?? 6;
    const failed = opts.failed ?? 0;
    const running = opts.running ?? 0;
    const head = sha(number);
    const sum = (key: "additions" | "deletions") => files.reduce((n, f) => n + f[key], 0);
    const runs: Array<[string, number]> = [
      ["SUCCESS", passed],
      ["FAILURE", failed],
      ["IN_PROGRESS", running],
    ].filter((entry): entry is [string, number] => Number(entry[1]) > 0);
    const names = ["build", "lint", "types", "unit", "integration", "migrations", "smoke", "docs"];
    const reviews = opts.reviews ?? [];
    return {
      repo,
      id: `PR_${number}`,
      number,
      title,
      url: `https://github.com/${repo}/pull/${number}`,
      author: actor(authorLogin),
      state: opts.state ?? "OPEN",
      isDraft: opts.isDraft ?? false,
      createdAt: minutesAgo(minutes + 300),
      updatedAt: minutesAgo(minutes),
      mergedAt: opts.mergedAt ?? null,
      additions: sum("additions"),
      deletions: sum("deletions"),
      changedFiles: files.length,
      headRefOid: head,
      headRefName: title
        .toLowerCase()
        .replace(/[^a-z]+/g, "-")
        .slice(0, 32),
      baseRefName: "main",
      viewerDidAuthor: authorLogin === "robin",
      reviewDecision: opts.reviewDecision ?? null,
      mergeable: "MERGEABLE",
      mergeStateStatus: opts.mergeStateStatus ?? (failed ? "UNSTABLE" : "CLEAN"),
      bodyHTML: opts.body ? toHtml(opts.body) : "",
      diffs: files,
      files: { nodes: files.map((f) => ({ path: f.filename, viewerViewedState: "UNVIEWED" })) },
      reviewRequests: { nodes: (opts.asked ?? []).map((login) => ({ requestedReviewer: actor(login) })) },
      reviews: { nodes: reviews },
      latestReviews: { nodes: reviews },
      opinions: { nodes: reviews.filter((r) => r.state !== "COMMENTED") },
      viewerLatestReview: null,
      viewerLatestReviewRequest: null,
      reviewThreads: { nodes: opts.threads ?? [] },
      comments: { nodes: opts.comments ?? [] },
      statusCheckRollup: {
        contexts: {
          checkRunCountsByState: runs.map(([state, count]) => ({ state, count })),
          statusContextCountsByState: [],
        },
      },
      checks: {
        contexts: {
          nodes: runs
            .flatMap(([state, n]) => Array<string>(n).fill(state))
            .map((state, i) => ({
              __typename: "CheckRun",
              name: names[i] ?? `check-${i + 1}`,
              conclusion: state === "IN_PROGRESS" ? null : state,
              status: state === "IN_PROGRESS" ? state : "COMPLETED",
              detailsUrl: "https://github.com/",
            })),
        },
      },
    };
  };

  const REFUNDS = makeFile(
    "payments/refunds.py",
    `@@ -18,16 +18,29 @@ class Refunds:
     def __init__(self, ledger, gateway):
         self.ledger = ledger
         self.gateway = gateway
 
-    def refund(self, charge, amount):
-        self.gateway.refund(charge.id, amount)
-        self.ledger.record(charge.id, -amount)
+    def refund(self, charge, amount, key=None):
+        """Refund part of a charge. The same key never refunds twice."""
+        if amount <= 0:
+            raise ValueError("A refund needs a positive amount")
+        key = key or f"refund:{charge.id}"
+        if self.ledger.seen(key):
+            return self.ledger.find(key)
+        if self.refunded(charge) + amount > charge.amount:
+            raise TooMuch(charge.id)
+        receipt = self.gateway.refund(charge.id, amount, key=key)
+        self.ledger.record(key, -amount)
+        return receipt
 
     def refunded(self, charge):
-        return sum(e.amount for e in self.ledger.entries(charge.id))
+        # Refunds are stored as negative entries.
+        return -sum(e.amount for e in self.ledger.entries(charge.id) if e.amount < 0)
 
 
 class TooMuch(Exception):
     pass`,
  );

  const LEDGER = makeFile(
    "payments/ledger.py",
    `@@ -7,9 +7,15 @@ class Ledger:
     def entries(self, charge):
         return [e for e in self.rows if e.charge == charge]
 
-    def record(self, charge, amount):
-        self.rows.append(Entry(charge, amount))
+    def seen(self, key):
+        return key in self.keys
+
+    def find(self, key):
+        return self.keys[key]
+
+    def record(self, key, amount):
+        self.keys[key] = Entry(key, amount)
 
     def total(self):
         return sum(e.amount for e in self.rows)`,
  );

  const REFUND_TESTS = makeFile(
    "tests/test_refunds.py",
    `@@ -0,0 +1,14 @@
+from payments.refunds import Refunds, TooMuch
+
+
+def test_a_repeated_request_refunds_once(shop):
+    first = shop.refunds.refund(shop.charge, 500, key="r-1")
+    again = shop.refunds.refund(shop.charge, 500, key="r-1")
+    assert first == again
+    assert shop.gateway.calls == 1
+
+
+def test_more_than_the_charge_is_refused(shop):
+    with raises(TooMuch):
+        shop.refunds.refund(shop.charge, shop.charge.amount + 1)`,
    "added",
  );

  const RETRY = makeFile(
    "web/lib/retry.ts",
    `@@ -1,9 +1,14 @@
 export async function retry<T>(run: () => Promise<T>, times = 3): Promise<T> {
-  for (let i = 0; i < times; i++) {
-    try { return await run(); } catch {}
+  let last: unknown;
+  for (let turn = 0; turn < times; turn++) {
+    try {
+      return await run();
+    } catch (error) {
+      last = error;
+      await wait(2 ** turn * 200);
+    }
   }
-  throw new Error("gave up");
+  throw last;
 }`,
  );

  const HARBOR = "kennel/harbor";
  const LANTERN = "kennel/lantern";

  return [
    pull(HARBOR, 412, "Make refunds idempotent and cap them at the charge", "maya-lindqvist", 95, {
      files: [REFUNDS, LEDGER, REFUND_TESTS],
      asked: ["robin"],
      reviewDecision: "REVIEW_REQUIRED",
      mergeStateStatus: "BLOCKED",
      body: "Support refunded one order twice last week because the browser sent the request again.\n\nA refund now takes a key and runs once for each key. It also refuses more than what is left of the charge.",
      comments: [
        overview(
          sha(412),
          "2 open bugs to fix before merging",
          "A refund now carries a key, so a repeated request returns the first receipt. Refunds above the charge are refused.\n\nTwo refunds of one charge without a key share `refund:<charge>`, so the second one never reaches the gateway.",
          80,
        ),
        comment("maya-lindqvist", "Robin, can you look at the key? I am not sure the default is right.", 90),
      ],
      threads: [
        thread("payments/refunds.py", 26, [
          comment(
            "garmrr",
            finding(
              "high",
              "A second partial refund is silently skipped",
              "Without a key, every refund of a charge uses `refund:{charge.id}`. After a first partial refund, a second one finds that key, returns the old receipt and refunds nothing. The caller sees a success.\n\nBuild the default from the amount and the refunds so far, or make the key required.",
              true,
            ),
            82,
            "Bot",
          ),
        ]),
        thread("payments/ledger.py", 17, [
          comment(
            "garmrr",
            finding(
              "medium",
              "Refunds no longer count towards the total",
              "`record` now writes to `self.keys` and `total` still sums `self.rows`, so a refund stops lowering the balance.\n\nAppend the entry to `self.rows` as well.",
            ),
            82,
            "Bot",
          ),
        ]),
        thread(
          "payments/refunds.py",
          24,
          [
            comment("devon-abara", "Should zero be allowed for a goodwill note?", 70),
            comment("maya-lindqvist", "No, those go through `notes`.", 60),
          ],
          { isResolved: true, viewerCanResolve: false, viewerCanUnresolve: true },
        ),
      ],
    }),
    pull(LANTERN, 230, "Wait longer between retries and keep the last error", "devon-abara", 34, {
      files: [RETRY],
      asked: ["robin"],
      running: 2,
      passed: 4,
      body: "The old loop retried at once and hid why it failed.",
    }),
    pull(HARBOR, 398, "Move webhooks to the new signing keys", "tomasz-wrona", 1500, {
      files: [smallFile("webhooks/verify.py", 48, 22), smallFile("webhooks/keys.py", 31, 0)],
      reviews: [review("robin", "CHANGES_REQUESTED", sha(7), 2900, "The old keys have to keep working for a day.")],
      comments: [
        overview(
          sha(398),
          "All clear, safe to merge",
          "Both the old and the new key are accepted until the switch date.",
          1480,
        ),
      ],
    }),
    pull(HARBOR, 409, "Show the settlement date on invoices", "robin", 160, {
      files: [smallFile("invoices/render.py", 37, 9), smallFile("invoices/totals.py", 12, 4)],
      failed: 1,
      passed: 5,
      asked: ["maya-lindqvist"],
      comments: [overview(sha(409), "1 open bug, your call", "Invoices now show when the money arrives.", 150)],
      threads: [
        thread("invoices/render.py", 14, [
          comment(
            "garmrr",
            finding(
              "medium",
              "The date is a day early west of Greenwich",
              "The settlement date is read in UTC and printed as a local date.",
            ),
            150,
            "Bot",
          ),
        ]),
      ],
    }),
    pull(LANTERN, 226, "Load the map only when it is on screen", "robin", 300, {
      files: [smallFile("web/map/Map.tsx", 26, 41)],
      reviews: [
        review("maya-lindqvist", "APPROVED", sha(226), 200, "Lovely, first paint feels instant."),
        review("garmrr", "APPROVED", sha(226), 280),
      ],
      comments: [
        overview(
          sha(226),
          "All clear, safe to merge",
          "The map loads when it scrolls into view and keeps its height before that.",
          280,
        ),
      ],
    }),
    pull(HARBOR, 415, "Split the nightly export into batches", "robin", 6, {
      files: [
        smallFile("exports/nightly.py", 88, 53),
        smallFile("exports/batch.py", 64, 0),
        smallFile("tests/test_exports.py", 71, 12),
      ],
      asked: ["devon-abara", "maya-lindqvist"],
      running: 5,
      passed: 1,
    }),
    pull(LANTERN, 221, "Replace the date picker", "ines-carvalho", 2600, {
      files: [smallFile("web/forms/DatePicker.tsx", 140, 212)],
      reviews: [review("devon-abara", "CHANGES_REQUESTED", sha(221), 2400, "Arrow keys do not move the day.")],
      comments: [overview(sha(221), "All clear, safe to merge", "", 2500)],
    }),
    pull(HARBOR, 401, "Try a queue in front of the gateway", "robin", 4300, {
      files: [smallFile("gateway/queue.py", 120, 0)],
      isDraft: true,
    }),
    pull(LANTERN, 219, "Cache tiles for offline use", "maya-lindqvist", 1300, {
      files: [smallFile("web/map/tiles.ts", 52, 8)],
      state: "MERGED",
      mergedAt: minutesAgo(1300),
      reviews: [review("robin", "APPROVED", sha(219), 1400)],
    }),
    pull(HARBOR, 396, "Stop logging full card tokens", "robin", 3000, {
      files: [smallFile("payments/log.py", 9, 9)],
      state: "MERGED",
      mergedAt: minutesAgo(3000),
      reviews: [review("tomasz-wrona", "APPROVED", sha(396), 3100)],
    }),
  ];
}

export class SampleGitHub implements GitHubTransport {
  private readonly pulls: SamplePull[];
  private readonly viewerLogin: string;
  private lastId = 9000;

  constructor(viewerLogin = "robin") {
    this.pulls = buildSamplePulls();
    this.viewerLogin = viewerLogin;
  }

  liveStatus(repo: string, number: number): LiveReviewStatus | null {
    if (repo === "kennel/lantern" && number === 230) {
      return { running: { alive: true, since: minutesAgo(4), sha: sha(230) } };
    }
    if (repo === "kennel/harbor" && number === 415) {
      return { queued: [{ since: minutesAgo(2) }] };
    }
    return null;
  }

  private find(repo: string, number: number): SamplePull {
    const found = this.pulls.find((p) => p.repo === repo && p.number === number);
    if (!found) throw new GitHubError(404, "GitHub has no such pull request, or you cannot see it");
    return found;
  }

  private viewPull(p: SamplePull): RawPullRequest {
    const threads = (p.reviewThreads?.nodes ?? []).map((t) => ({
      ...t,
      first: { nodes: (t.comments?.nodes ?? []).slice(0, 1) },
      last: { nodes: (t.comments?.nodes ?? []).slice(-1) },
    }));
    const latest = [...p.latestReviews.nodes].reverse().find((r) => r.author?.login === this.viewerLogin) ?? null;
    const requested = p.reviewRequests.nodes.some((r) => r.requestedReviewer?.login === this.viewerLogin);
    return {
      ...p,
      viewerDidAuthor: p.author?.login === this.viewerLogin,
      reviewThreads: { nodes: threads },
      viewerLatestReview: latest,
      viewerLatestReviewRequest: requested ? { id: "RR" } : null,
    };
  }

  private said(body: string): RawComment {
    const id = ++this.lastId;
    return {
      id: `C_${id}`,
      databaseId: id,
      author: actor(this.viewerLogin),
      body,
      bodyHTML: toHtml(body),
      createdAt: new Date().toISOString(),
      url: `https://github.com/#comment-${id}`,
    };
  }

  async repositories(): Promise<{ repositories: GitHubRepoRef[]; left: string[] }> {
    const names = [...new Set(this.pulls.map((p) => p.repo))];
    return {
      repositories: names.map((name) => ({ id: name, name, pushed: "2026-01-01T00:00:00Z" })),
      left: [],
    };
  }

  async queue(ids: string[]): Promise<GitHubQueueResponse> {
    return {
      viewer: actor(this.viewerLogin),
      nodes: ids.map((id) => {
        const own = this.pulls.filter((p) => p.repo === id).map((p) => this.viewPull(p));
        const open = own.filter((p) => p.state === "OPEN");
        return {
          nameWithOwner: id,
          open: { totalCount: open.length, nodes: open },
          merged: { nodes: own.filter((p) => p.state === "MERGED") },
        };
      }),
      refused: new Set(),
    };
  }

  async pull(repo: string, number: number): Promise<GitHubPullResponse> {
    const pr = this.find(repo, number);
    return {
      viewer: actor(this.viewerLogin),
      repository: {
        nameWithOwner: pr.repo,
        viewerPermission: "WRITE",
        viewerDefaultMergeMethod: "SQUASH",
        pullRequest: this.viewPull(pr),
      },
      refused: new Set(),
    };
  }

  async files(repo: string, number: number): Promise<GitHubFileEntry[]> {
    return this.find(repo, number).diffs;
  }

  async head(repo: string, number: number): Promise<string> {
    return this.find(repo, number).headRefOid;
  }

  async review(repo: string, number: number, payload: GitHubReviewPayload): Promise<unknown> {
    const pr = this.find(repo, number);
    if (pr.author?.login === this.viewerLogin && payload.event !== "COMMENT") {
      throw new GitHubError(
        422,
        `Can not ${payload.event === "APPROVE" ? "approve" : "request changes on"} your own pull request`,
      );
    }
    const stateMap: Record<string, string> = {
      APPROVE: "APPROVED",
      REQUEST_CHANGES: "CHANGES_REQUESTED",
      COMMENT: "COMMENTED",
    };
    const state = stateMap[payload.event] ?? "COMMENTED";
    const comment = this.said(payload.body ?? "");
    const made: RawReview = {
      id: comment.id,
      author: actor(this.viewerLogin),
      state,
      commit: { oid: payload.commit_id },
      submittedAt: new Date().toISOString(),
      bodyHTML: payload.body ? toHtml(payload.body) : "",
      url: comment.url,
    };
    pr.reviews?.nodes.push(made);
    pr.latestReviews.nodes = [...pr.latestReviews.nodes.filter((r) => r.author?.login !== this.viewerLogin), made];
    if (state !== "COMMENTED") {
      pr.opinions.nodes = [...pr.opinions.nodes.filter((r) => r.author?.login !== this.viewerLogin), made];
    }
    pr.reviewRequests.nodes = pr.reviewRequests.nodes.filter((r) => r.requestedReviewer?.login !== this.viewerLogin);
    if (pr.reviewDecision && state !== "COMMENTED") pr.reviewDecision = state;
    if (state === "APPROVED" && pr.mergeStateStatus === "BLOCKED") pr.mergeStateStatus = "CLEAN";
    for (const inline of payload.comments) {
      pr.reviewThreads?.nodes.push({
        id: `T_${++this.lastId}`,
        isResolved: false,
        isOutdated: false,
        path: inline.path,
        line: inline.line,
        startLine: inline.start_line ?? null,
        originalLine: inline.line,
        diffSide: inline.side,
        subjectType: "LINE",
        viewerCanResolve: true,
        viewerCanUnresolve: false,
        viewerCanReply: true,
        comments: { nodes: [this.said(inline.body)] },
      });
    }
    return { id: this.lastId };
  }

  async comment(repo: string, number: number, body: string): Promise<unknown> {
    const pr = this.find(repo, number);
    pr.comments?.nodes.push(this.said(body));
    return { ok: true };
  }

  async reply(repo: string, number: number, commentId: number, body: string): Promise<unknown> {
    const pr = this.find(repo, number);
    const thread = pr.reviewThreads?.nodes.find((t) => t.comments?.nodes[0]?.databaseId === commentId);
    if (!thread) throw new GitHubError(404, "Comment not found");
    thread.comments?.nodes.push(this.said(body));
    return { ok: true };
  }

  async merge(repo: string, number: number, shaValue: string): Promise<unknown> {
    const pr = this.find(repo, number);
    if (shaValue !== pr.headRefOid) {
      throw new GitHubError(409, "Head branch was modified. Review and try the merge again.");
    }
    pr.state = "MERGED";
    pr.mergedAt = new Date().toISOString();
    return { merged: true };
  }

  async resolve(id: string, resolved: boolean): Promise<void> {
    const thread = this.pulls.flatMap((p) => p.reviewThreads?.nodes ?? []).find((t) => t.id === id);
    if (!thread) throw new GitHubError(404, "Thread not found");
    thread.isResolved = resolved;
    thread.viewerCanResolve = !resolved;
    thread.viewerCanUnresolve = resolved;
  }

  async view(id: string, path: string, viewed: boolean): Promise<void> {
    const pr = this.pulls.find((p) => p.id === id);
    const file = pr?.files?.nodes.find((f) => f.path === path);
    if (file) file.viewerViewedState = viewed ? "VIEWED" : "UNVIEWED";
  }
}

let cachedSample: SampleGitHub | null = null;

export function getSampleGitHub(): SampleGitHub {
  cachedSample ??= new SampleGitHub();
  return cachedSample;
}
