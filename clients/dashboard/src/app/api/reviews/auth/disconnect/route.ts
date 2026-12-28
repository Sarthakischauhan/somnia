import { type NextRequest, NextResponse } from "next/server";

import { GITHUB_SESSION_COOKIE, reviewCookieOptions } from "@/lib/reviews/session";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  if (request.headers.get("origin") !== request.nextUrl.origin) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }
  const response = new NextResponse(null, { status: 204 });
  response.headers.set("Cache-Control", "no-store");
  response.cookies.set(GITHUB_SESSION_COOKIE, "", reviewCookieOptions(0));
  return response;
}
