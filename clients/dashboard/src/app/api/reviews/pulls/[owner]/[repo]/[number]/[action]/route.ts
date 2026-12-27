import { type NextRequest, NextResponse } from "next/server";

import { isReviewAction, reviewActions } from "@/lib/reviews/actions";
import { GitHubError } from "@/lib/reviews/github";
import { resolveReviewContext } from "@/lib/reviews/session";

export const dynamic = "force-dynamic";

const SEGMENT = /^[\w.-]+$/;
const PR_NUMBER = /^[1-9]\d{0,8}$/;
const MAX_BODY_BYTES = 1_000_000;

function json(data: unknown, status = 200) {
  return NextResponse.json(data, { status, headers: { "Cache-Control": "no-store" } });
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ owner: string; repo: string; number: string; action: string }> },
) {
  const { owner, repo, number, action } = await context.params;
  if (!SEGMENT.test(owner) || !SEGMENT.test(repo) || !PR_NUMBER.test(number) || !isReviewAction(action)) {
    return json({ error: "Not found" }, 404);
  }

  const origin = request.headers.get("origin");
  if (origin !== request.nextUrl.origin) {
    return json({ error: "This has to come from the review queue" }, 403);
  }

  if (Number(request.headers.get("content-length")) > MAX_BODY_BYTES) {
    return json({ error: "That is too long" }, 413);
  }

  const ctx = await resolveReviewContext();
  if (!ctx.ok) {
    return json(
      {
        error: ctx.error,
        code: ctx.code,
        canConnectApp: ctx.canConnectApp,
        canReconnectSupabase: ctx.canReconnectSupabase,
      },
      ctx.status,
    );
  }

  const body = (await request.json().catch(() => null)) as Record<string, unknown> | null;
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return json({ error: "That is not JSON" }, 400);
  }

  try {
    await reviewActions[action](ctx.github, `${owner}/${repo}`, Number(number), body);
    return json({ done: true });
  } catch (error) {
    if (error instanceof GitHubError) {
      const status =
        error.status === 401
          ? 401
          : error.status >= 400 && error.status < 500
            ? error.status
            : 502;
      return json(
        {
          error: error.message,
          ...(status === 401 ? { code: "github-connect" } : {}),
        },
        status,
      );
    }
    return json({ error: "GitHub took too long to answer" }, 504);
  }
}
