import { botName, createReaders } from "./findings.ts";
import type { GitHubTransport } from "./github.ts";
import { arrangeQueue, buildGates, buildRow, personOf } from "./sections.ts";
import type { LiveReviewStatus, PullDetail, QueueData, RawPullRequest, TalkItem } from "./types.ts";

const WEEK_MS = 7 * 86_400_000;

const MERGE_BLOCKERS: Record<string, string | null> = {
  CLEAN: null,
  UNSTABLE: null,
  HAS_HOOKS: null,
  UNKNOWN: "GitHub is still checking whether this can merge",
  BEHIND: "The branch is behind and has to be updated first",
  BLOCKED: "Branch protection blocks this merge",
  DIRTY: "Conflicts have to be solved first",
};

export interface ReviewServiceOptions {
  botLogin?: string;
  sample?: boolean;
  liveStatus?: (repo: string, number: number) => LiveReviewStatus | null;
}

export async function fetchQueueData(
  github: GitHubTransport,
  options: ReviewServiceOptions = {},
): Promise<QueueData> {
  const { repositories, left } = await github.repositories();
  const { viewer, nodes, refused } = await github.queue(repositories.map((r) => r.id));
  const bot = botName(options.botLogin);
  const since = new Date(Date.now() - WEEK_MS).toISOString();
  const viewerLogin = viewer?.login ?? "ghost";

  const pulls = nodes
    .filter((repo): repo is NonNullable<typeof repo> => Boolean(repo))
    .flatMap((repo) => [
      ...repo.open.nodes
        .filter((pr): pr is RawPullRequest => Boolean(pr))
        .map((pr) =>
          buildRow(
            { ...pr, viewer: viewerLogin },
            repo.nameWithOwner,
            createReaders(
              bot,
              pr.comments?.nodes ?? [],
              pr.isDraft ? null : (options.liveStatus?.(repo.nameWithOwner, pr.number) ?? null),
            ),
          ),
        ),
      ...repo.merged.nodes
        .filter((pr): pr is RawPullRequest => Boolean(pr && pr.mergedAt && pr.mergedAt > since))
        .map((pr) =>
          buildRow({ ...pr, viewer: viewerLogin }, repo.nameWithOwner, createReaders(bot, [], null)),
        ),
    ]);

  const more = nodes
    .filter((repo): repo is NonNullable<typeof repo> => Boolean(repo && repo.open.totalCount > repo.open.nodes.length))
    .map((repo) => repo.nameWithOwner);

  return {
    viewer: { login: viewerLogin, avatar: viewer?.avatarUrl ?? null },
    sections: arrangeQueue(pulls),
    repositories: repositories.map((r) => r.name),
    left,
    more,
    checksHidden: refused.has("statusCheckRollup"),
    sample: Boolean(options.sample),
  };
}

export async function fetchPullDetail(
  github: GitHubTransport,
  repo: string,
  number: number,
  options: ReviewServiceOptions = {},
): Promise<PullDetail> {
  const [data, files] = await Promise.all([github.pull(repo, number), github.files(repo, number)]);
  const { viewer, repository, refused } = data;
  const pr = repository.pullRequest;
  const bot = botName(options.botLogin);
  const viewerLogin = viewer?.login ?? "ghost";

  const read = createReaders(
    bot,
    pr.comments?.nodes ?? [],
    pr.isDraft ? null : (options.liveStatus?.(repository.nameWithOwner, number) ?? null),
  );
  const summary = buildRow({ ...pr, viewer: viewerLogin }, repository.nameWithOwner, read);
  const viewed = new Map((pr.files?.nodes ?? []).map((f) => [f.path, f.viewerViewedState === "VIEWED"]));
  const hidden = refused.has("statusCheckRollup") || refused.has("checks");
  const writes = ["ADMIN", "MAINTAIN", "WRITE"].includes(repository.viewerPermission);

  const talk: TalkItem[] = [
    ...(pr.comments?.nodes ?? [])
      .filter((c) => c.url !== read.overview?.url)
      .map((c) => ({
        id: c.id ?? c.url,
        author: personOf(c.author),
        html: c.bodyHTML ?? "",
        at: c.createdAt ?? pr.createdAt,
        url: c.url,
      })),
    ...(pr.reviews?.nodes ?? [])
      .filter((r) => r.state !== "PENDING" && (r.bodyHTML || r.state !== "COMMENTED"))
      .map((r) => ({
        id: r.id ?? `${r.state}-${r.submittedAt ?? ""}`,
        author: personOf(r.author),
        html: r.bodyHTML ?? "",
        at: r.submittedAt ?? pr.updatedAt,
        url: r.url ?? pr.url,
        review: r.state,
      })),
  ].sort((a, b) => a.at.localeCompare(b.at));

  const mergeBlocked = !writes
    ? "You cannot merge in this repository"
    : pr.isDraft
      ? "This is a draft"
      : (pr.mergeStateStatus ? (MERGE_BLOCKERS[pr.mergeStateStatus] ?? null) : null);

  return {
    ...summary,
    viewer: { login: viewerLogin, avatar: viewer?.avatarUrl ?? null },
    id: pr.id ?? `${repository.nameWithOwner}#${pr.number}`,
    body: pr.bodyHTML ?? "",
    about: read.overview?.about ?? null,
    overview: read.overview?.url ?? null,
    gates: buildGates(summary, hidden),
    sample: Boolean(options.sample),
    merge: {
      method: repository.viewerDefaultMergeMethod,
      blocked: mergeBlocked,
    },
    checkList: (pr.checks?.contexts.nodes ?? []).map((c) => ({
      name: c.name ?? c.context ?? "check",
      state: c.conclusion ?? c.state ?? c.status ?? "PENDING",
      url: c.detailsUrl ?? c.targetUrl ?? null,
    })),
    talk,
    threads: (pr.reviewThreads?.nodes ?? []).map((t) => ({
      id: t.id,
      path: t.path ?? "",
      line: t.subjectType === "FILE" ? null : (t.line ?? null),
      was: t.originalLine ?? null,
      start: t.startLine ?? null,
      side: t.diffSide ?? "RIGHT",
      resolved: t.isResolved,
      outdated: Boolean(t.isOutdated),
      finding: read.finding(t),
      canReply: Boolean(t.viewerCanReply),
      canResolve: Boolean(t.isResolved ? t.viewerCanUnresolve : t.viewerCanResolve),
      comments: (t.comments?.nodes ?? []).map((c, idx) => ({
        id: c.databaseId ?? idx + 1,
        author: personOf(c.author),
        text: c.body.split("\n", 1)[0].slice(0, 140),
        html: c.bodyHTML ?? "",
        at: c.createdAt ?? pr.updatedAt,
        url: c.url,
      })),
    })),
    diffs: files.map((f) => ({
      path: f.filename,
      was: f.previous_filename ?? null,
      status: f.status,
      additions: f.additions,
      deletions: f.deletions,
      patch: f.patch ?? null,
      viewed: viewed.get(f.filename) ?? false,
    })),
  };
}
