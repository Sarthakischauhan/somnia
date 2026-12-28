export function safeLocalRedirect(
  raw: string | null | undefined,
  origin: string,
  options: { fallback: string; requiredPrefix?: string } = { fallback: "/memories" },
): string {
  const { fallback, requiredPrefix } = options;
  if (
    !raw ||
    !raw.startsWith("/") ||
    raw.startsWith("//") ||
    raw.includes("\\") ||
    raw.includes("\r") ||
    raw.includes("\n") ||
    raw.includes("\0")
  ) {
    return fallback;
  }

  try {
    const base = new URL(origin);
    const target = new URL(raw, base.origin);
    if (
      target.origin !== base.origin ||
      !target.pathname.startsWith("/") ||
      target.pathname.startsWith("//") ||
      target.pathname === "/auth" ||
      target.pathname.startsWith("/auth/")
    ) {
      return fallback;
    }
    if (
      requiredPrefix &&
      target.pathname !== requiredPrefix &&
      !target.pathname.startsWith(`${requiredPrefix}/`)
    ) {
      return fallback;
    }
    return target.pathname + target.search;
  } catch {
    return fallback;
  }
}
