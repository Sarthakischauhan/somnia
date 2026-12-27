export interface Person {
  login: string;
  avatar: string | null;
  bot: boolean;
}

export type ReviewerState = "approved" | "changes" | "commented" | "asked";

export interface Reviewer extends Person {
  state: ReviewerState;
  current: boolean;
  team?: boolean;
}

export interface ChecksSummary {
  passed: number;
  failed: number;
  running: number;
}

export interface CheckItem {
  name: string;
  state: string;
  url: string | null;
}

export interface FindingCounts {
  high: number;
  medium: number;
  other: number;
}

export type GarmrrState =
  | "reviewing"
  | "stalled"
  | "queued"
  | "behind"
  | "safe"
  | "block"
  | "call"
  | "unsure"
  | "failed"
  | "outdated"
  | "none";

export interface GarmrrStatus {
  state: GarmrrState;
  since?: string;
  sha?: string | null;
  headline?: string;
  reason?: string;
}

export interface ViewerStanding {
  asked: boolean;
  state: ReviewerState | null;
  current: boolean;
}

export interface ApprovalSummary {
  state: "changes" | "approved" | "required" | "none";
  by: string[];
}

export type SectionId =
  | "review"
  | "returned"
  | "ready"
  | "waiting"
  | "author"
  | "drafts"
  | "merged";

export interface PullRow {
  repo: string;
  number: number;
  title: string;
  url: string;
  state: string;
  draft: boolean;
  mine: boolean;
  author: Person;
  created: string;
  updated: string;
  additions: number;
  deletions: number;
  files: number;
  head: string;
  branch: string;
  base: string;
  decision: string | null;
  conflict: boolean;
  reviewers: Reviewer[];
  findings: FindingCounts;
  conversations: number;
  checks: ChecksSummary | null;
  garmrr: GarmrrStatus;
  you: ViewerStanding;
  approval: ApprovalSummary;
  section: SectionId;
  why: string | null;
}

export interface QueueSection {
  id: SectionId;
  title: string;
  pulls: PullRow[];
}

export interface QueueData {
  viewer: {
    login: string;
    avatar: string | null;
  };
  sections: QueueSection[];
  repositories: string[];
  left: string[];
  more: string[];
  checksHidden: boolean;
  sample: boolean;
}

export interface Gate {
  id: string;
  name: string;
  ok: boolean | null;
  detail: string;
}

export interface FindingMeta {
  title: string;
  severity: "high" | "medium" | null;
  reproduced: boolean;
  tested: boolean;
  profile: string | null;
  model: string | null;
}

export interface TalkItem {
  id: string;
  author: Person;
  html: string;
  at: string;
  url: string;
  review?: string;
}

export interface ThreadComment {
  id: number;
  author: Person;
  text: string;
  html: string;
  at: string;
  url: string;
}

export interface ReviewThread {
  id: string;
  path: string;
  line: number | null;
  was: number | null;
  start: number | null;
  side: "LEFT" | "RIGHT";
  resolved: boolean;
  outdated: boolean;
  late?: boolean;
  finding: FindingMeta | null;
  canReply: boolean;
  canResolve: boolean;
  comments: ThreadComment[];
}

export interface DiffFile {
  path: string;
  was: string | null;
  status: string;
  additions: number;
  deletions: number;
  patch: string | null;
  viewed: boolean;
}

export type MergeMethod = "MERGE" | "SQUASH" | "REBASE";

export interface PullDetail extends PullRow {
  viewer: {
    login: string;
    avatar: string | null;
  };
  id: string;
  body: string;
  about: string | null;
  overview: string | null;
  gates: Gate[];
  sample: boolean;
  newer?: boolean;
  merge: {
    method: MergeMethod;
    blocked: string | null;
  };
  checkList: CheckItem[];
  talk: TalkItem[];
  threads: ReviewThread[];
  diffs: DiffFile[];
}

export type ReviewEvent = "APPROVE" | "REQUEST_CHANGES" | "COMMENT";

export interface DraftComment {
  id: number;
  head: string;
  path: string;
  line: number;
  side: "LEFT" | "RIGHT";
  start?: number;
  body: string;
}

export interface DraftReview {
  body: string;
  comments: DraftComment[];
}

export interface LiveReviewStatus {
  running?: {
    alive: boolean;
    since: string;
    sha?: string | null;
  } | null;
  queued?: Array<{ since: string }>;
  failed?: {
    since: string;
    reason?: string;
  } | null;
}

export interface OverviewMeta {
  sha: string;
  headline: string;
  url: string;
  about: string | null;
  verdict: "safe" | "block" | "call" | "unsure";
}

export interface RawActor {
  login?: string | null;
  avatarUrl?: string | null;
  __typename?: string | null;
  name?: string | null;
  slug?: string | null;
}

export interface RawComment {
  id?: string;
  databaseId?: number;
  author?: RawActor | null;
  body: string;
  bodyHTML?: string;
  createdAt?: string;
  url: string;
}

export interface RawReview {
  id?: string;
  author?: RawActor | null;
  state: string;
  submittedAt?: string;
  bodyHTML?: string;
  url?: string;
  commit?: { oid?: string | null } | null;
}

export interface RawReviewThread {
  id: string;
  isResolved: boolean;
  isOutdated?: boolean;
  path?: string;
  line?: number | null;
  startLine?: number | null;
  diffSide?: "LEFT" | "RIGHT";
  originalLine?: number | null;
  subjectType?: string;
  viewerCanResolve?: boolean;
  viewerCanUnresolve?: boolean;
  viewerCanReply?: boolean;
  first?: { nodes: RawComment[] };
  last?: { nodes: RawComment[] };
  comments?: { nodes: RawComment[] };
}

export interface RawStatusRollup {
  contexts: {
    checkRunCountsByState?: Array<{ state: string; count: number }> | null;
    statusContextCountsByState?: Array<{ state: string; count: number }> | null;
  };
}

export interface RawPullRequest {
  id?: string;
  number: number;
  title: string;
  url: string;
  isDraft: boolean;
  state: string;
  createdAt: string;
  updatedAt: string;
  mergedAt: string | null;
  additions: number;
  deletions: number;
  changedFiles: number;
  headRefOid: string;
  headRefName: string;
  baseRefName: string;
  viewerDidAuthor: boolean;
  reviewDecision: string | null;
  mergeable: string | null;
  mergeStateStatus?: string | null;
  bodyHTML?: string;
  author: RawActor | null;
  reviewRequests: { nodes: Array<{ requestedReviewer: RawActor | null }> };
  latestReviews: { nodes: RawReview[] };
  opinions: { nodes: RawReview[] };
  reviews?: { nodes: RawReview[] };
  viewerLatestReview: { state: string; commit?: { oid?: string | null } | null } | null;
  viewerLatestReviewRequest: { id: string } | null;
  statusCheckRollup: RawStatusRollup | null;
  comments?: { nodes: RawComment[] };
  reviewThreads?: { nodes: RawReviewThread[] };
  files?: { nodes: Array<{ path: string; viewerViewedState: string }> };
  checks?: {
    contexts: {
      nodes: Array<{
        __typename: string;
        name?: string;
        conclusion?: string | null;
        status?: string;
        detailsUrl?: string | null;
        context?: string;
        state?: string;
        targetUrl?: string | null;
      }>;
    };
  } | null;
}
