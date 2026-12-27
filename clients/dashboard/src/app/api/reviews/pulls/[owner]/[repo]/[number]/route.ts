import { type NextRequest, NextResponse } from "next/server";

import { GitHubError } from "@/lib/reviews/github";
import { fetchPullDetail } from "@/lib/reviews/service";
import { resolveReviewContext } from "@/lib/reviews/session";

export const dynamic = "force-dynamic";

const SEGMENT = /^[\w.-]+$/;
const PR_NUMBER = /^[1-9]\d{0,8}$/;

function json(data: unknown, status = 200) {
  return NextResponse.json(data, { status, headers: { "Cache-Control": "no-store" } });
}

export async function GET(
  _request: NextRequest,
  context: { params: Promise<{ owner: string; repo: string; number: string }> },
) {
  const { owner, repo, number } = await context.params;
  if (!SEGMENT.test(owner) || !SEGMENT.test(repo) || !PR_NUMBER.test(number)) {
    return json({ error: "Not found" }, 404);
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

  try {
    const data = await fetchPullDetail(ctx.github, `${owner}/${repo}`, Number(number), {
      sample: ctx.sample,
      liveStatus: ctx.liveStatus,
    });
    return json(data);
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
