import { GitHubError, type GitHubTransport } from "./github.ts";

const MOST_TEXT = 60_000;
const EVENTS = new Set(["APPROVE", "REQUEST_CHANGES", "COMMENT"]);
const METHODS = new Set(["MERGE", "SQUASH", "REBASE"]);
const SIDES = new Set(["LEFT", "RIGHT"]);

function refuse(status: number, message: string): never {
  throw new GitHubError(status, message);
}

function isPositiveInt(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value > 0;
}

function requireText(value: unknown, needed = true): string {
  const said = typeof value === "string" ? value.trim() : "";
  if (said.length > MOST_TEXT) refuse(422, "That is too long for GitHub");
  if (!said && needed) refuse(422, "Write something first");
  return said;
}

function parseInlineComment(raw: unknown) {
  const comment = raw as Record<string, unknown> | null;
  const side = comment?.side;
  if (typeof comment?.path !== "string" || !isPositiveInt(comment.line) || typeof side !== "string" || !SIDES.has(side)) {
    refuse(422, "A comment needs a line in the diff");
  }
  const start = comment.start;
  const range =
    isPositiveInt(start) && start < comment.line
      ? { start_line: start, start_side: side as "LEFT" | "RIGHT" }
      : {};
  return {
    path: comment.path,
    line: comment.line,
    side: side as "LEFT" | "RIGHT",
    body: requireText(comment.body),
    ...range,
  };
}

export type ReviewActionName = "reviews" | "comments" | "replies" | "merge" | "threads" | "viewed";

export const reviewActions: Record<
  ReviewActionName,
  (github: GitHubTransport, repo: string, number: number, body: Record<string, unknown>) => Promise<unknown>
> = {
  async reviews(github, repo, number, { event, body, head, comments = [] }) {
    if (
      typeof event !== "string" ||
      !EVENTS.has(event) ||
      typeof head !== "string" ||
      !/^[0-9a-f]{40}$/.test(head) ||
      !Array.isArray(comments) ||
      comments.length > 100
    ) {
      refuse(400, "That is not a review");
    }
    const said = requireText(body, event === "REQUEST_CHANGES" || (event === "COMMENT" && !comments.length));
    if (event === "APPROVE" && (await github.head(repo, number)) !== head) {
      refuse(409, "New commits arrived while you were reading. Look at them before you approve");
    }
    return github.review(repo, number, {
      commit_id: head,
      event,
      ...(said ? { body: said } : {}),
      comments: comments.map(parseInlineComment),
    });
  },
  comments(github, repo, number, { body }) {
    return github.comment(repo, number, requireText(body));
  },
  replies(github, repo, number, { comment, body }) {
    if (!isPositiveInt(comment)) refuse(400, "Which comment?");
    return github.reply(repo, number, comment, requireText(body));
  },
  merge(github, repo, number, { head, method }) {
    if (typeof method !== "string" || !METHODS.has(method) || typeof head !== "string" || !/^[0-9a-f]{40}$/.test(head)) {
      refuse(400, "That is not a merge");
    }
    return github.merge(repo, number, head, method.toLowerCase());
  },
  threads(github, _repo, _number, { id, resolved }) {
    return github.resolve(String(id), resolved === true);
  },
  viewed(github, _repo, _number, { id, path, viewed }) {
    return github.view(String(id), String(path), viewed === true);
  },
};

export function isReviewAction(name: string): name is ReviewActionName {
  return Object.hasOwn(reviewActions, name);
}
