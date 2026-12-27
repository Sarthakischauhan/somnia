import "server-only";

import { cookies } from "next/headers";

import { getSupabaseConfig } from "@/lib/supabase/config";
import { createSupabaseClient } from "@/lib/supabase/server";
import { GitHubClient, type GitHubTransport } from "./github";
import { getSampleGitHub } from "./sample";
import type { LiveReviewStatus } from "./types";

const encoder = new TextEncoder();
const HOURS_8 = 8 * 3600;

export const GITHUB_SESSION_COOKIE = "somnia_gh_session";
export const GITHUB_LOGIN_COOKIE = "somnia_gh_login";

function toBase64Url(bytes: Uint8Array): string {
  return Buffer.from(bytes).toString("base64url");
}

function fromBase64Url(text: string): Uint8Array {
  return new Uint8Array(Buffer.from(text, "base64url"));
}

async function sha256(text: string): Promise<Uint8Array> {
  const digest = await crypto.subtle.digest("SHA-256", encoder.encode(text));
  return new Uint8Array(digest);
}

export function randomToken(): string {
  return toBase64Url(crypto.getRandomValues(new Uint8Array(32)));
}

export async function pkceChallenge(verifier: string): Promise<string> {
  return toBase64Url(await sha256(verifier));
}

function getSessionSecret(): string | null {
  const secret = process.env.GITHUB_SESSION_SECRET?.trim() || process.env.SESSION_SECRET?.trim();
  return secret && secret.length >= 32 ? secret : null;
}

export function isGitHubAppOAuthReady(): boolean {
  return Boolean(
    process.env.GITHUB_CLIENT_ID?.trim() &&
      process.env.GITHUB_CLIENT_SECRET?.trim() &&
      getSessionSecret(),
  );
}

export function isSampleMode(): boolean {
  return process.env.GARMRR_SAMPLE === "true";
}

async function importSealKey(): Promise<CryptoKey | null> {
  const secret = getSessionSecret();
  if (!secret) return null;
  const raw = await sha256(`somnia-reviews-session:${secret}`);
  return crypto.subtle.importKey("raw", raw as BufferSource, "AES-GCM", false, ["encrypt", "decrypt"]);
}

export async function sealPayload(use: string, value: Record<string, unknown>): Promise<string | null> {
  const key = await importSealKey();
  if (!key) return null;
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const encrypted = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv: iv as BufferSource, additionalData: encoder.encode(use) as BufferSource },
    key,
    encoder.encode(JSON.stringify(value)) as BufferSource,
  );
  const combined = new Uint8Array(iv.length + encrypted.byteLength);
  combined.set(iv, 0);
  combined.set(new Uint8Array(encrypted), iv.length);
  return toBase64Url(combined);
}

export async function openPayload<T extends { until: number }>(use: string, sealed: string): Promise<T | null> {
  const key = await importSealKey();
  if (!key || !sealed) return null;
  try {
    const bytes = fromBase64Url(sealed);
    if (bytes.length <= 12) return null;
    const decrypted = await crypto.subtle.decrypt(
      {
        name: "AES-GCM",
        iv: bytes.slice(0, 12) as BufferSource,
        additionalData: encoder.encode(use) as BufferSource,
      },
      key,
      bytes.slice(12) as BufferSource,
    );
    const parsed = JSON.parse(new TextDecoder().decode(decrypted)) as T;
    return parsed.until > Date.now() ? parsed : null;
  } catch {
    return null;
  }
}

export function reviewCookieOptions(maxAge: number) {
  return {
    httpOnly: true,
    sameSite: "lax" as const,
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge,
  };
}

export async function storeGitHubTokenCookie(token: string, expiresInSeconds = HOURS_8): Promise<boolean> {
  const seconds = Math.min(Math.max(60, expiresInSeconds), HOURS_8);
  const sealed = await sealPayload("session", { token, until: Date.now() + seconds * 1000 });
  if (!sealed) return false;
  const cookieStore = await cookies();
  cookieStore.set(GITHUB_SESSION_COOKIE, sealed, reviewCookieOptions(seconds));
  return true;
}

export async function clearGitHubTokenCookie(): Promise<void> {
  const cookieStore = await cookies();
  cookieStore.set(GITHUB_SESSION_COOKIE, "", reviewCookieOptions(0));
}

export async function readGitHubToken(): Promise<string | null> {
  const cookieStore = await cookies();
  const sealed = cookieStore.get(GITHUB_SESSION_COOKIE)?.value;
  if (sealed) {
    const opened = await openPayload<{ token: string; until: number }>("session", sealed);
    if (opened?.token) return opened.token;
  }
  const envToken = process.env.GITHUB_TOKEN?.trim();
  return envToken || null;
}

export type ReviewContextResult =
  | {
      ok: true;
      github: GitHubTransport;
      sample: boolean;
      liveStatus?: (repo: string, number: number) => LiveReviewStatus | null;
    }
  | {
      ok: false;
      status: 401 | 503;
      error: string;
      code: "unauthenticated" | "github-connect" | "github-setup";
      canConnectApp: boolean;
      canReconnectSupabase: boolean;
    };

export async function resolveReviewContext(): Promise<ReviewContextResult> {
  const supabaseConfig = getSupabaseConfig();
  if (supabaseConfig) {
    const supabase = await createSupabaseClient();
    const { data: sessionData, error: sessionError } = supabase
      ? await supabase.auth.getSession()
      : { data: { session: null }, error: null };
    const accessToken = sessionData.session?.access_token;
    if (sessionError || !accessToken) {
      return {
        ok: false,
        status: 401,
        error: "Sign in to Somnia first",
        code: "unauthenticated",
        canConnectApp: false,
        canReconnectSupabase: false,
      };
    }
    const { data: userData, error: userError } = await supabase!.auth.getUser(accessToken);
    if (userError || !userData.user || userData.user.is_anonymous) {
      return {
        ok: false,
        status: 401,
        error: "Sign in to Somnia first",
        code: "unauthenticated",
        canConnectApp: false,
        canReconnectSupabase: false,
      };
    }
  }

  if (isSampleMode()) {
    const sample = getSampleGitHub();
    return {
      ok: true,
      github: sample,
      sample: true,
      liveStatus: (repo, number) => sample.liveStatus(repo, number),
    };
  }

  const token = await readGitHubToken();
  if (token) {
    return {
      ok: true,
      github: new GitHubClient(token),
      sample: false,
    };
  }

  const hasSecret = Boolean(getSessionSecret());
  const canConnectApp = isGitHubAppOAuthReady();
  const canReconnectSupabase = Boolean(supabaseConfig && hasSecret);

  if (!canConnectApp && !canReconnectSupabase) {
    return {
      ok: false,
      status: 503,
      error: "Set GITHUB_SESSION_SECRET (32+ chars) or GITHUB_TOKEN to enable the GitHub PR review queue",
      code: "github-setup",
      canConnectApp: false,
      canReconnectSupabase: false,
    };
  }

  return {
    ok: false,
    status: 401,
    error: "Connect GitHub to watch and review pull requests",
    code: "github-connect",
    canConnectApp,
    canReconnectSupabase,
  };
}
