/** Stale, pinned, provenance, and expiry display helpers for the memories dashboard. */

import type { Memory } from "@/lib/api/types";

export interface MemoryFlags {
  pinned: boolean;
  stale: boolean;
}

export function readFlags(params: { pinned?: string | string[]; stale?: string | string[] }): MemoryFlags {
  const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);
  return { pinned: first(params.pinned) === "true", stale: first(params.stale) === "true" };
}

export function isStale(memory: Pick<Memory, "stale_at">): boolean {
  return memory.stale_at !== null;
}

export function matchesFlags(memory: Pick<Memory, "pinned" | "stale_at">, flags: MemoryFlags): boolean {
  if (flags.pinned && !memory.pinned) return false;
  if (flags.stale && !isStale(memory)) return false;
  return true;
}

/** Page a list that was filtered in the dashboard, because the list API has no pinned or stale filter. */
export function slicePage<T>(items: T[], offset: number, size: number): T[] {
  return items.slice(offset, offset + size);
}

export function shortCommit(commit: string): string {
  return commit.length > 7 ? commit.slice(0, 7) : commit;
}

export function fileName(path: string): string {
  const parts = path.split("/").filter(Boolean);
  return parts.length > 0 ? parts[parts.length - 1] : path;
}

export type ExpiryState = "none" | "active" | "expired";

export function expiryState(validUntil: string | null, now: Date = new Date()): ExpiryState {
  if (!validUntil) return "none";
  const until = new Date(validUntil);
  if (Number.isNaN(until.getTime())) return "none";
  return until.getTime() <= now.getTime() ? "expired" : "active";
}

/** Repo sent with a verify verdict. Global memories match any repo, but the API requires one. */
export function stalenessRepo(repo: string | null): string {
  return repo && repo.trim() ? repo : "global";
}

export function canVerify(memory: Pick<Memory, "archived_at" | "superseded_by">): boolean {
  return memory.archived_at === null && memory.superseded_by === null;
}
