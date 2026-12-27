import type { FindingReaders } from "./findings.ts";
import type {
  ApprovalSummary,
  ChecksSummary,
  GarmrrStatus,
  Gate,
  LiveReviewStatus,
  OverviewMeta,
  Person,
  PullRow,
  QueueSection,
  RawActor,
  RawPullRequest,
  RawStatusRollup,
  Reviewer,
  ReviewerState,
  SectionId,
} from "./types.ts";

export const SECTIONS: ReadonlyArray<readonly [SectionId, string]> = [
  ["review", "Needs your review"],
  ["returned", "Returned to you"],
  ["ready", "Ready to merge"],
  ["waiting", "Waiting for reviewers"],
  ["author", "Waiting for author"],
  ["drafts", "Drafts"],
  ["merged", "Recently merged"],
];

const FAILED = new Set([
  "FAILURE",
  "ERROR",
  "TIMED_OUT",
  "CANCELLED",
  "ACTION_REQUIRED",
  "STARTUP_FAILURE",
  "STALE",
]);

const PASSED = new Set(["SUCCESS", "NEUTRAL", "SKIPPED", "COMPLETED"]);

const STATES: Record<string, ReviewerState | undefined> = {
  APPROVED: "approved",
  CHANGES_REQUESTED: "changes",
  COMMENTED: "commented",
};

export function countLabel(n: number, noun: string): string {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

function joinNames(people: string[]): string {
  return people.length < 3 ? people.join(" and ") : `${people[0]} and ${people.length - 1} others`;
}

export function personOf(who: RawActor | null | undefined): Person {
  return {
    login: who?.login ?? "ghost",
    avatar: who?.avatarUrl ?? null,
    bot: who?.__typename === "Bot",
  };
}

export function summarizeChecks(rollup: RawStatusRollup | null | undefined): ChecksSummary | null {
  if (!rollup) return null;
  const { checkRunCountsByState = [], statusContextCountsByState = [] } = rollup.contexts;
  const sum: ChecksSummary = { passed: 0, failed: 0, running: 0 };
  for (const { state, count } of [...(checkRunCountsByState ?? []), ...(statusContextCountsByState ?? [])]) {
    sum[FAILED.has(state) ? "failed" : PASSED.has(state) ? "passed" : "running"] += count;
  }
  return sum.passed + sum.failed + sum.running ? sum : null;
}

export function collectReviewers(pr: RawPullRequest): Reviewer[] {
  const people = new Map<string, Reviewer>();
  const add = (who: RawActor, state: ReviewerState, sha: string | null | undefined) => {
    const login = who.login ?? "ghost";
    people.set(login, { ...personOf(who), state, current: sha === pr.headRefOid });
  };
  for (const r of pr.latestReviews.nodes) {
    const state = STATES[r.state];
    if (r.author && state) add(r.author, state, r.commit?.oid);
  }
  for (const r of pr.opinions.nodes) {
    const state = STATES[r.state];
    if (r.author && state) add(r.author, state, r.commit?.oid);
  }
  if (pr.author?.login) people.delete(pr.author.login);
  for (const { requestedReviewer: who } of pr.reviewRequests.nodes) {
    if (!who) continue;
    const login = who.login ?? who.name ?? "team";
    people.set(login, {
      ...personOf({ ...who, login }),
      team: who.__typename === "Team",
      state: "asked",
      current: true,
    });
  }
  return [...people.values()];
}

export function garmrrStatus(
  head: string,
  seen: OverviewMeta | null,
  live: LiveReviewStatus | null,
): GarmrrStatus {
  const { running, queued = [], failed } = live ?? {};
  const now = Boolean(running && (!running.sha || running.sha === head));
  if (now && running) {
    return { state: running.alive ? "reviewing" : "stalled", since: running.since, sha: running.sha ?? null };
  }
  if (queued.length) return { state: "queued", since: queued[0].since };
  if (running?.alive) return { state: "behind", since: running.since, sha: running.sha ?? null };
  if (seen?.sha === head) return { state: seen.verdict, headline: seen.headline };
  if (failed) return { state: "failed", since: failed.since, reason: failed.reason };
  return seen ? { state: "outdated", sha: seen.sha } : { state: "none" };
}

export function approvalSummary(pr: Pick<PullRow, "reviewers" | "decision">): ApprovalSummary {
  const standing = (state: ReviewerState) =>
    pr.reviewers.filter((r) => r.state === state).map((r) => r.login);
  const changes = standing("changes");
  const approved = standing("approved");
  if (pr.decision === "CHANGES_REQUESTED" || changes.length) return { state: "changes", by: changes };
  if (pr.decision === "APPROVED" || (!pr.decision && approved.length)) return { state: "approved", by: approved };
  return { state: pr.decision === "REVIEW_REQUIRED" ? "required" : "none", by: standing("asked") };
}

function placeMine(pr: PullRow): readonly [SectionId, string | null] {
  const { high, medium, other } = pr.findings;
  const open = high + medium + other;
  const reasons = [
    pr.approval.state === "changes" &&
      (pr.approval.by.length ? `${joinNames(pr.approval.by)} asked for changes` : "Changes requested"),
    open && `${countLabel(open, "open finding")} from garmrr`,
    pr.conversations && `${countLabel(pr.conversations, "conversation")} to answer`,
    pr.checks?.failed && `${countLabel(pr.checks.failed, "check")} failed`,
    pr.conflict && `Conflicts with ${pr.base}`,
  ].filter((reason): reason is string => Boolean(reason));
  if (reasons.length) return ["returned", reasons.join(", ")];
  if (pr.approval.state === "approved") {
    return ["ready", pr.approval.by.length ? `Approved by ${joinNames(pr.approval.by)}` : "Approved"];
  }
  if (pr.approval.state === "none" && !pr.approval.by.length && pr.garmrr.state === "safe") {
    return ["ready", "garmrr found nothing, and no review is required"];
  }
  return ["waiting", pr.approval.by.length ? `Waiting for ${joinNames(pr.approval.by)}` : "No reviewer yet"];
}

function placeTheirs(pr: PullRow): readonly [SectionId, string | null] {
  const {
    you,
    approval: { state, by },
  } = pr;
  const people = pr.reviewers.filter((r) => !r.bot);
  if (you.asked) return ["review", you.state ? "Asked for your review again" : "Asked for your review"];
  if (you.state && you.state !== "approved" && !you.current) return ["review", "New commits since your review"];
  if (!people.length) return ["review", "No reviewer yet"];
  if (state === "changes") return ["author", by.length ? `${joinNames(by)} asked for changes` : "Changes requested"];
  if (state === "approved") return ["ready", by.length ? `Approved by ${joinNames(by)}` : "Approved"];
  if (you.state === "commented") {
    return pr.conversations ? ["author", "You commented"] : ["review", "You commented and have not decided"];
  }
  return ["waiting", by.length ? `Waiting for ${joinNames(by)}` : "Needs another approval"];
}

export function placePull(pr: PullRow): readonly [SectionId, string | null] {
  if (pr.state === "MERGED") return ["merged", null];
  if (pr.draft) return ["drafts", null];
  return pr.mine ? placeMine(pr) : placeTheirs(pr);
}

export function arrangeQueue(pulls: PullRow[]): QueueSection[] {
  const newest = (a: PullRow, b: PullRow) => b.updated.localeCompare(a.updated);
  return SECTIONS.map(([id, title]) => {
    const found = pulls.filter((p) => p.section === id).sort(newest);
    return { id, title, pulls: id === "review" ? found.reverse() : found };
  });
}

export function buildRow(
  pr: RawPullRequest & { viewer: string },
  repo: string,
  { finding, overview, live, conversation }: FindingReaders,
): PullRow {
  const all = (pr.reviewThreads?.nodes ?? []).filter((t) => !t.isResolved);
  const findings = { high: 0, medium: 0, other: 0 };
  let conversations = 0;
  for (const thread of all) {
    const found = finding(thread);
    if (found) findings[found.severity ?? "other"] += 1;
    else if (conversation(thread) !== pr.author?.login) conversations += 1;
  }
  const people = collectReviewers(pr);
  const latest = pr.viewerLatestReview;
  const standing = people.find((r) => r.login === pr.viewer && r.state !== "asked");
  const base: PullRow = {
    repo,
    number: pr.number,
    title: pr.title,
    url: pr.url,
    state: pr.state,
    draft: pr.isDraft,
    mine: pr.viewerDidAuthor,
    author: personOf(pr.author),
    created: pr.createdAt,
    updated: pr.mergedAt ?? pr.updatedAt,
    additions: pr.additions,
    deletions: pr.deletions,
    files: pr.changedFiles,
    head: pr.headRefOid,
    branch: pr.headRefName,
    base: pr.baseRefName,
    decision: pr.reviewDecision,
    conflict: pr.mergeable === "CONFLICTING",
    reviewers: people,
    findings,
    conversations,
    checks: summarizeChecks(pr.statusCheckRollup),
    garmrr: garmrrStatus(pr.headRefOid, overview, live),
    you: {
      asked:
        Boolean(pr.viewerLatestReviewRequest) ||
        people.some((r) => r.login === pr.viewer && r.state === "asked"),
      state: standing?.state ?? (latest?.state ? (STATES[latest.state] ?? null) : null),
      current: standing?.current ?? latest?.commit?.oid === pr.headRefOid,
    },
    approval: { state: "none", by: [] },
    section: "waiting",
    why: null,
  };
  base.approval = approvalSummary(base);
  const [section, why] = placePull(base);
  base.section = section;
  base.why = why;
  return base;
}

export function buildGates(pr: PullRow, checksHidden: boolean): Gate[] {
  const { high, medium, other } = pr.findings;
  const open = high + medium + other;
  const { state, by } = pr.approval;
  const saidMap: Partial<Record<GarmrrStatus["state"], string>> = {
    reviewing: "Reviewing now",
    stalled: "Stopped in the middle, and will start again",
    queued: "Waiting for its turn",
    behind: "Reviewing an older commit",
    failed:
      pr.garmrr.reason === "quota"
        ? "Gave up: the model account is out of quota"
        : "Gave up after three tries",
    outdated: "Has not seen the newest commit",
    none: "Has not reviewed this yet",
  };
  const said = saidMap[pr.garmrr.state];
  const reviewDetails: Record<ApprovalSummary["state"], string> = {
    approved: by.length ? `Approved by ${joinNames(by)}` : "Approved",
    changes: by.length ? `${joinNames(by)} asked for changes` : "Changes requested",
    required: by.length ? `Approval required, asked ${joinNames(by)}` : "Approval required, nobody asked yet",
    none: by.length ? `Asked ${joinNames(by)}` : "No approval required",
  };
  return [
    {
      id: "garmrr",
      name: "garmrr",
      ok: open ? false : pr.garmrr.state === "safe" ? true : null,
      detail: [
        said,
        open
          ? countLabel(open, "open finding")
          : said
            ? null
            : ["block", "call"].includes(pr.garmrr.state)
              ? "Every finding is closed"
              : pr.garmrr.headline,
      ]
        .filter(Boolean)
        .join(", "),
    },
    {
      id: "review",
      name: "Review",
      ok: state === "approved" ? true : state === "none" ? null : false,
      detail: reviewDetails[state],
    },
    {
      id: "checks",
      name: "Checks",
      ok: !pr.checks ? null : pr.checks.failed ? false : pr.checks.running ? null : true,
      detail: checksHidden
        ? "Checks could not be read for this token"
        : !pr.checks
          ? "None on this commit"
          : [
              pr.checks.failed && `${pr.checks.failed} failed`,
              pr.checks.running && `${pr.checks.running} running`,
              pr.checks.passed && `${pr.checks.passed} passed`,
            ]
              .filter(Boolean)
              .join(", "),
    },
    {
      id: "conversations",
      name: "Conversations",
      ok: !pr.conversations,
      detail: pr.conversations
        ? `${countLabel(pr.conversations, "conversation")} waiting for the author`
        : "All answered",
    },
    {
      id: "conflicts",
      name: "Conflicts",
      ok: !pr.conflict,
      detail: pr.conflict ? `Conflicts with ${pr.base}` : `None with ${pr.base}`,
    },
  ];
}
