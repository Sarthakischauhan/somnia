import type { RawActor, RawPullRequest } from "./types.ts";

const PERSON = "login avatarUrl __typename";
const ROW = `
  number title url isDraft state createdAt updatedAt mergedAt additions deletions changedFiles
  headRefOid headRefName baseRefName viewerDidAuthor reviewDecision mergeable
  author { ${PERSON} }
  reviewRequests(first: 20) { nodes { requestedReviewer { __typename
    ... on User { login avatarUrl } ... on Bot { login avatarUrl } ... on Mannequin { login avatarUrl } ... on Team { name slug } } } }
  latestReviews(first: 30) { nodes { state submittedAt commit { oid } author { ${PERSON} } } }
  opinions: latestOpinionatedReviews(first: 30) { nodes { state submittedAt commit { oid } author { ${PERSON} } } }
  viewerLatestReview { state commit { oid } }
  viewerLatestReviewRequest { id }
  statusCheckRollup { contexts(first: 1) {
    checkRunCountsByState { state count } statusContextCountsByState { state count } } }`;

const QUEUE = `query Queue($ids: [ID!]!) {
  viewer { ${PERSON} }
  nodes(ids: $ids) { ... on Repository { nameWithOwner
    open: pullRequests(states: OPEN, first: 40, orderBy: {field: UPDATED_AT, direction: DESC}) { totalCount nodes { ${ROW}
      comments(first: 20) { nodes { author { login } body url } }
      reviewThreads(first: 60) { nodes { isResolved
        first: comments(first: 1) { nodes { author { login } body } }
        last: comments(last: 1) { nodes { author { login } } } } }
    } }
    merged: pullRequests(states: MERGED, first: 10, orderBy: {field: UPDATED_AT, direction: DESC}) { nodes { ${ROW} } }
  } }
}`;

const PULL = `query Pull($owner: String!, $name: String!, $number: Int!) {
  viewer { ${PERSON} }
  repository(owner: $owner, name: $name) {
    nameWithOwner viewerPermission viewerDefaultMergeMethod
    pullRequest(number: $number) { ${ROW}
      id bodyHTML mergeStateStatus
      comments(first: 100) { nodes { id author { ${PERSON} } body bodyHTML createdAt url } }
      reviews(first: 100) { nodes { id author { ${PERSON} } state bodyHTML submittedAt url } }
      reviewThreads(first: 100) { nodes { id isResolved isOutdated path line startLine diffSide originalLine subjectType
        viewerCanResolve viewerCanUnresolve viewerCanReply
        comments(first: 50) { nodes { databaseId author { ${PERSON} } body bodyHTML createdAt url } } } }
      files(first: 100) { nodes { path viewerViewedState } }
      checks: statusCheckRollup { contexts(first: 100) { nodes { __typename
        ... on CheckRun { name conclusion status detailsUrl }
        ... on StatusContext { context state targetUrl } } } }
    }
  }
}`;

const RESOLVE = `mutation Resolve($id: ID!) { resolveReviewThread(input: {threadId: $id}) { thread { isResolved } } }`;
const UNRESOLVE = `mutation Unresolve($id: ID!) { unresolveReviewThread(input: {threadId: $id}) { thread { isResolved } } }`;
const VIEWED = `mutation Viewed($id: ID!, $path: String!) { markFileAsViewed(input: {pullRequestId: $id, path: $path}) { clientMutationId } }`;
const UNVIEWED = `mutation Unviewed($id: ID!, $path: String!) { unmarkFileAsViewed(input: {pullRequestId: $id, path: $path}) { clientMutationId } }`;

export const QUERIES = { QUEUE, PULL, RESOLVE, UNRESOLVE, VIEWED, UNVIEWED };

const MOST_REPOSITORIES = 30;
const MOST_FILES = 300;

export class GitHubError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export interface GitHubRepoRef {
  id: string;
  name: string;
  pushed: string;
  installation?: number;
}

export interface GitHubQueueResponse {
  viewer: RawActor;
  nodes: Array<{
    nameWithOwner: string;
    open: { totalCount: number; nodes: Array<RawPullRequest | null> };
    merged: { nodes: Array<RawPullRequest | null> };
  } | null>;
  refused: Set<string>;
}

export interface GitHubPullResponse {
  viewer: RawActor;
  repository: {
    nameWithOwner: string;
    viewerPermission: string;
    viewerDefaultMergeMethod: "MERGE" | "SQUASH" | "REBASE";
    pullRequest: RawPullRequest;
  };
  refused: Set<string>;
}

export interface GitHubFileEntry {
  filename: string;
  previous_filename?: string | null;
  status: string;
  additions: number;
  deletions: number;
  patch?: string | null;
}

export interface GitHubReviewPayload {
  commit_id: string;
  event: string;
  body?: string;
  comments: Array<{
    path: string;
    line: number;
    side: "LEFT" | "RIGHT";
    body: string;
    start_line?: number;
    start_side?: "LEFT" | "RIGHT";
  }>;
}

export interface GitHubTransport {
  repositories(): Promise<{ repositories: GitHubRepoRef[]; left: string[] }>;
  queue(ids: string[]): Promise<GitHubQueueResponse>;
  pull(repo: string, number: number): Promise<GitHubPullResponse>;
  files(repo: string, number: number): Promise<GitHubFileEntry[]>;
  head(repo: string, number: number): Promise<string>;
  review(repo: string, number: number, review: GitHubReviewPayload): Promise<unknown>;
  comment(repo: string, number: number, body: string): Promise<unknown>;
  reply(repo: string, number: number, comment: number, body: string): Promise<unknown>;
  merge(repo: string, number: number, sha: string, method: string): Promise<unknown>;
  resolve(id: string, resolved: boolean): Promise<void>;
  view(id: string, path: string, viewed: boolean): Promise<void>;
}

interface RawRestRepo {
  node_id: string;
  full_name: string;
  pushed_at?: string | null;
  archived?: boolean;
}

interface GraphQLErrorItem {
  type?: string;
  message?: string;
  path?: Array<string | number>;
}

export class GitHubClient implements GitHubTransport {
  private readonly root: string;
  private readonly token: string;
  private readonly fetchImpl: typeof fetch;

  constructor(token: string, options?: { root?: string; fetchImpl?: typeof fetch }) {
    this.root = (options?.root || process.env.GITHUB_API_URL || "https://api.github.com").replace(/\/$/, "");
    this.token = token;
    this.fetchImpl = options?.fetchImpl ?? fetch;
  }

  async send<T>(method: string, path: string, body?: unknown): Promise<T> {
    const res = await this.fetchImpl(this.root + path, {
      method,
      redirect: "manual",
      signal: AbortSignal.timeout(25_000),
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${this.token}`,
        "User-Agent": "somnia-reviews",
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
    });
    const answer = (await res.json().catch(() => null)) as {
      message?: string;
      errors?: Array<string | { message?: string }>;
    } | null;
    if (res.ok) return answer as T;
    const details = (answer?.errors ?? [])
      .map((entry) => (typeof entry === "string" ? entry : entry.message))
      .filter((entry): entry is string => typeof entry === "string");
    throw new GitHubError(res.status, [answer?.message ?? "GitHub did not answer", ...details].join(". "));
  }

  async graphql<T extends Record<string, unknown>>(
    query: string,
    variables: Record<string, unknown>,
  ): Promise<T & { refused: Set<string> }> {
    const payload = await this.send<{
      data?: T | null;
      errors?: GraphQLErrorItem[];
      message?: string;
    }>("POST", "/graphql", { query, variables });
    const errors = payload.errors ?? [];
    if (!payload.data || (errors.length && Object.values(payload.data).every((value) => value === null))) {
      throw new GitHubError(
        errors[0]?.type === "NOT_FOUND" ? 404 : 502,
        errors[0]?.message ?? payload.message ?? "GitHub did not answer",
      );
    }
    const refused = new Set<string>(
      errors
        .filter((e) => e.type === "FORBIDDEN")
        .flatMap((e) => (e.path ?? []).map((segment) => String(segment))),
    );
    return { ...payload.data, refused };
  }

  private async installationRepositories(): Promise<GitHubRepoRef[]> {
    try {
      const { installations } = await this.send<{ installations: Array<{ id: number }> }>(
        "GET",
        "/user/installations?per_page=100",
      );
      if (!installations?.length) return [];
      const found = await Promise.all(
        installations.map(async ({ id }) => {
          const { repositories } = await this.send<{ repositories: RawRestRepo[] }>(
            "GET",
            `/user/installations/${id}/repositories?per_page=100`,
          );
          return repositories
            .filter((r) => !r.archived)
            .map((r) => ({ id: r.node_id, name: r.full_name, pushed: r.pushed_at ?? "", installation: id }));
        }),
      );
      return found.flat();
    } catch (error) {
      if (error instanceof GitHubError && (error.status === 403 || error.status === 404)) {
        return [];
      }
      throw error;
    }
  }

  private async userRepositories(): Promise<GitHubRepoRef[]> {
    const repos = await this.send<RawRestRepo[]>(
      "GET",
      "/user/repos?sort=pushed&direction=desc&per_page=100&affiliation=owner,collaborator,organization_member",
    );
    return repos
      .filter((r) => !r.archived)
      .map((r) => ({ id: r.node_id, name: r.full_name, pushed: r.pushed_at ?? "" }));
  }

  async repositories(): Promise<{ repositories: GitHubRepoRef[]; left: string[] }> {
    const installed = await this.installationRepositories();
    const list = installed.length ? installed : await this.userRepositories();
    const deduped = [...new Map(list.map((repo) => [repo.id, repo])).values()].sort((a, b) =>
      b.pushed.localeCompare(a.pushed),
    );
    return {
      repositories: deduped.slice(0, MOST_REPOSITORIES),
      left: deduped.slice(MOST_REPOSITORIES).map((r) => r.name),
    };
  }

  async queue(ids: string[]): Promise<GitHubQueueResponse> {
    if (!ids.length) {
      const data = await this.graphql<{ viewer: RawActor }>(
        `query Viewer { viewer { ${PERSON} } }`,
        {},
      );
      return { viewer: data.viewer, nodes: [], refused: data.refused };
    }
    return this.graphql<Omit<GitHubQueueResponse, "refused">>(QUEUE, { ids });
  }

  async pull(repo: string, number: number): Promise<GitHubPullResponse> {
    const [owner, name] = repo.split("/");
    const data = await this.graphql<{
      viewer: RawActor;
      repository: GitHubPullResponse["repository"] | null;
    }>(PULL, { owner, name, number });
    if (!data.repository?.pullRequest) {
      throw new GitHubError(404, "GitHub has no such pull request, or you cannot see it");
    }
    return { viewer: data.viewer, repository: data.repository, refused: data.refused };
  }

  async files(repo: string, number: number): Promise<GitHubFileEntry[]> {
    const files: GitHubFileEntry[] = [];
    for (let page = 1; files.length < MOST_FILES; page += 1) {
      const found = await this.send<GitHubFileEntry[]>(
        "GET",
        `/repos/${repo}/pulls/${number}/files?per_page=100&page=${page}`,
      );
      files.push(...found);
      if (found.length < 100) break;
    }
    return files;
  }

  async head(repo: string, number: number): Promise<string> {
    const pr = await this.send<{ head: { sha: string } }>("GET", `/repos/${repo}/pulls/${number}`);
    return pr.head.sha;
  }

  review(repo: string, number: number, review: GitHubReviewPayload): Promise<unknown> {
    return this.send("POST", `/repos/${repo}/pulls/${number}/reviews`, review);
  }

  comment(repo: string, number: number, body: string): Promise<unknown> {
    return this.send("POST", `/repos/${repo}/issues/${number}/comments`, { body });
  }

  reply(repo: string, number: number, comment: number, body: string): Promise<unknown> {
    return this.send("POST", `/repos/${repo}/pulls/${number}/comments/${comment}/replies`, { body });
  }

  merge(repo: string, number: number, sha: string, method: string): Promise<unknown> {
    return this.send("PUT", `/repos/${repo}/pulls/${number}/merge`, { sha, merge_method: method });
  }

  async resolve(id: string, resolved: boolean): Promise<void> {
    await this.change(resolved ? RESOLVE : UNRESOLVE, { id });
  }

  async view(id: string, path: string, viewed: boolean): Promise<void> {
    await this.change(viewed ? VIEWED : UNVIEWED, { id, path });
  }

  private async change(mutation: string, variables: Record<string, unknown>): Promise<void> {
    const { errors } = await this.send<{ errors?: GraphQLErrorItem[] }>("POST", "/graphql", {
      query: mutation,
      variables,
    });
    if (errors?.length) {
      throw new GitHubError(errors[0].type === "FORBIDDEN" ? 403 : 422, errors[0].message ?? "Mutation failed");
    }
  }
}
