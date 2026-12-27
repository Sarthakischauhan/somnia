import { NextResponse } from "next/server";

import { GitHubError } from "@/lib/reviews/github";
import { fetchQueueData } from "@/lib/reviews/service";
import { resolveReviewContext } from "@/lib/reviews/session";

export const dynamic = "force-dynamic";

function json(data: unknown, status = 200) {
  return NextResponse.json(data, { status, headers: { "Cache-Control": "no-store" } });
}

export async function GET() {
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
    const data = await fetchQueueData(ctx.github, {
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
