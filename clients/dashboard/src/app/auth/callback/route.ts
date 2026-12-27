import { type NextRequest, NextResponse } from "next/server";

import { authErrorPath, isAuthServiceUnavailable } from "@/lib/auth-errors";
import { storeGitHubTokenCookie } from "@/lib/reviews/session";
import { createSupabaseClient } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

function safeNextPath(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/auth/")) {
    return "/memories";
  }
  return raw;
}

export async function GET(request: NextRequest) {
  const params = request.nextUrl.searchParams;
  const [code, ...extraCodes] = params.getAll("code");
  const cancelled = params.get("error") === "access_denied" || params.get("error_code") === "access_denied";
  let location = authErrorPath(cancelled ? "cancelled" : "callback");

  if (code && extraCodes.length === 0 && !params.has("error") && !params.has("error_code") && !params.has("error_description")) {
    try {
      const supabase = await createSupabaseClient({ writable: true });
      if (supabase) {
        const { data, error } = await supabase.auth.exchangeCodeForSession(code);
        if (!error && data.session) {
          if (data.session.provider_token) {
            await storeGitHubTokenCookie(data.session.provider_token);
          }
          location = safeNextPath(params.get("next"));
        } else if (isAuthServiceUnavailable(error)) {
          location = authErrorPath("unavailable");
        }
      } else {
        location = authErrorPath("configuration");
      }
    } catch {
      location = authErrorPath("unavailable");
    }
  }

  return new NextResponse(null, {
    status: 303,
    headers: { Location: location, "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer" },
  });
}
