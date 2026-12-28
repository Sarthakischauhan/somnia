import { type NextRequest, NextResponse } from "next/server";

import { safeLocalRedirect } from "@/lib/auth-redirect";
import {
  GITHUB_LOGIN_COOKIE,
  GITHUB_SESSION_COOKIE,
  isGitHubAppOAuthReady,
  openPayload,
  reviewCookieOptions,
  sealPayload,
} from "@/lib/reviews/session";

export const dynamic = "force-dynamic";

const HOURS_8 = 8 * 3600;

export async function GET(request: NextRequest) {
  const origin = request.nextUrl.origin;
  const failed = NextResponse.redirect(new URL("/reviews?github=failed", origin), 302);
  failed.headers.set("Cache-Control", "no-store");
  failed.cookies.set(GITHUB_LOGIN_COOKIE, "", reviewCookieOptions(0));

  if (!isGitHubAppOAuthReady()) return failed;

  const loginCookie = request.cookies.get(GITHUB_LOGIN_COOKIE)?.value ?? "";
  const started = await openPayload<{
    state: string;
    verifier: string;
    to: string;
    until: number;
  }>("login", loginCookie);

  const code = request.nextUrl.searchParams.get("code");
  const state = request.nextUrl.searchParams.get("state");
  if (!started || !code || started.state !== state) return failed;

  const tokenRes = await fetch(new URL("/login/oauth/access_token", process.env.GITHUB_URL || "https://github.com"), {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      "User-Agent": "somnia-reviews",
    },
    body: JSON.stringify({
      client_id: process.env.GITHUB_CLIENT_ID!.trim(),
      client_secret: process.env.GITHUB_CLIENT_SECRET!.trim(),
      code,
      redirect_uri: `${origin}/api/reviews/auth/callback`,
      code_verifier: started.verifier,
    }),
  });

  const answer = tokenRes.ok
    ? ((await tokenRes.json().catch(() => ({}))) as { access_token?: string; expires_in?: number })
    : {};

  if (!answer.access_token) return failed;

  const seconds = Math.min(answer.expires_in ?? HOURS_8, HOURS_8);
  const sealed = await sealPayload("session", {
    token: answer.access_token,
    until: Date.now() + seconds * 1000,
  });
  if (!sealed) return failed;

  const destination = safeLocalRedirect(started.to, origin, {
    fallback: "/reviews",
    requiredPrefix: "/reviews",
  });
  const response = NextResponse.redirect(new URL(destination, origin), 302);
  response.headers.set("Cache-Control", "no-store");
  response.cookies.set(GITHUB_SESSION_COOKIE, sealed, reviewCookieOptions(seconds));
  response.cookies.set(GITHUB_LOGIN_COOKIE, "", reviewCookieOptions(0));
  return response;
}
