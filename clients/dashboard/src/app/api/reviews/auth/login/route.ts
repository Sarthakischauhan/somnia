import { type NextRequest, NextResponse } from "next/server";

import {
  GITHUB_LOGIN_COOKIE,
  isGitHubAppOAuthReady,
  pkceChallenge,
  randomToken,
  reviewCookieOptions,
  sealPayload,
} from "@/lib/reviews/session";

export const dynamic = "force-dynamic";

function safeReturnPath(raw: string | null, origin: string): string {
  try {
    const target = new URL(raw || "/reviews", origin);
    if (target.origin === origin && target.pathname.startsWith("/reviews")) {
      return target.pathname + target.search;
    }
  } catch {}
  return "/reviews";
}

export async function GET(request: NextRequest) {
  if (!isGitHubAppOAuthReady()) {
    return NextResponse.redirect(new URL("/reviews", request.nextUrl.origin));
  }

  const state = randomToken();
  const verifier = randomToken();
  const minutes10 = 600;
  const to = safeReturnPath(request.nextUrl.searchParams.get("to"), request.nextUrl.origin);
  const sealed = await sealPayload("login", {
    state,
    verifier,
    to,
    until: Date.now() + minutes10 * 1000,
  });

  if (!sealed) {
    return NextResponse.redirect(new URL("/reviews", request.nextUrl.origin));
  }

  const github = new URL("/login/oauth/authorize", process.env.GITHUB_URL || "https://github.com");
  github.search = new URLSearchParams({
    client_id: process.env.GITHUB_CLIENT_ID!.trim(),
    redirect_uri: `${request.nextUrl.origin}/api/reviews/auth/callback`,
    state,
    code_challenge: await pkceChallenge(verifier),
    code_challenge_method: "S256",
  }).toString();

  const response = NextResponse.redirect(github.href, 302);
  response.headers.set("Cache-Control", "no-store");
  response.cookies.set(GITHUB_LOGIN_COOKIE, sealed, reviewCookieOptions(minutes10));
  return response;
}
