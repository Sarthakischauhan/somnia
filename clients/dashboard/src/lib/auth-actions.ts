"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { authErrorPath, isAuthServiceUnavailable } from "@/lib/auth-errors";
import { getSomniaApiUrl } from "@/lib/env";
import { clearGitHubTokenCookie } from "@/lib/reviews/session";
import { getSupabaseConfig } from "@/lib/supabase/config";
import { createSupabaseClient } from "@/lib/supabase/server";

async function getCallbackUrl(nextPath?: string) {
  const origin = (await headers()).get("origin");
  if (!origin) return null;

  try {
    const base = new URL(origin);
    const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(base.hostname);
    if (base.origin !== origin || !(base.protocol === "https:" || (base.protocol === "http:" && loopback))) {
      return null;
    }
    const callback = new URL("/auth/callback", base);
    if (nextPath && nextPath.startsWith("/") && !nextPath.startsWith("//")) {
      callback.searchParams.set("next", nextPath);
    }
    return callback.href;
  } catch {
    return null;
  }
}

async function startGitHubOAuth(nextPath?: string) {
  if (!getSupabaseConfig() || !getSomniaApiUrl()) redirect(authErrorPath("configuration"));
  const callbackUrl = await getCallbackUrl(nextPath);
  const scopes = process.env.GITHUB_OAUTH_SCOPES?.trim() || "repo";
  let url: string | null = null;
  let failure = authErrorPath("sign-in");
  if (callbackUrl) {
    try {
      const supabase = await createSupabaseClient({ writable: true });
      if (supabase) {
        const { data, error } = await supabase.auth.signInWithOAuth({
          provider: "github",
          options: { redirectTo: callbackUrl, skipBrowserRedirect: true, scopes },
        });
        if (!error) url = data.url;
        else if (isAuthServiceUnavailable(error)) failure = authErrorPath("unavailable");
      }
    } catch {
      failure = authErrorPath("unavailable");
    }
  }
  redirect(url ?? failure);
}

export async function signInWithGitHub() {
  await startGitHubOAuth();
}

export async function connectGitHubForReviews() {
  await startGitHubOAuth("/reviews");
}

export async function signOut() {
  let signedOut = false;
  try {
    await clearGitHubTokenCookie();
    const supabase = await createSupabaseClient({ writable: true });
    if (supabase) {
      const { error } = await supabase.auth.signOut({ scope: "local" });
      signedOut = !error;
    }
  } catch {
  }
  redirect(signedOut ? "/login" : authErrorPath("sign-out"));
}
