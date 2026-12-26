/** Quick Add Memory form values, validated into the POST /v1/memories body. */

import type { Schemas } from "@/lib/api/types";

export type MemoryCreateBody = Schemas["MemoryCreate"];
export type CreateMemoryType = MemoryCreateBody["type"];
export type CreateMemoryScope = MemoryCreateBody["scope"];

export const CREATE_MEMORY_TYPES: readonly CreateMemoryType[] = [
  "fact",
  "decision",
  "convention",
  "gotcha",
  "todo",
  "procedure",
];
export const CREATE_MEMORY_SCOPES: readonly CreateMemoryScope[] = ["global", "repo", "branch"];

export interface QuickAddForm {
  content: string;
  type: string;
  scope: string;
  repo: string;
  branch: string;
  pinned: boolean;
  /** datetime-local value, or empty for no expiry. */
  validUntil: string;
  /** Comma- or newline-separated paths. */
  filePaths: string;
  gitCommit: string;
  cues: string;
  avoidWhen: string;
  onFailureOnly: boolean;
}

export type QuickAddResult = { ok: true; body: MemoryCreateBody } | { ok: false; error: string };

export function parseFilePaths(text: string): string[] {
  const seen = new Set<string>();
  for (const part of text.split(/[\n,]/)) {
    const path = part.trim().replace(/^\.\//, "");
    if (path) seen.add(path);
  }
  return [...seen];
}

export function parsePhrases(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of text.split(/[\n,]/)) {
    const item = part.trim();
    if (!item) continue;
    const key = item.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(item);
  }
  return out;
}

function asType(value: string): CreateMemoryType | undefined {
  return CREATE_MEMORY_TYPES.find((t) => t === value);
}

function asScope(value: string): CreateMemoryScope | undefined {
  return CREATE_MEMORY_SCOPES.find((s) => s === value);
}

/** Validates the form the way the API does, and returns the request body or the first problem. */
export function buildQuickAdd(form: QuickAddForm, now: Date = new Date()): QuickAddResult {
  const content = form.content.trim();
  if (!content) return { ok: false, error: "Content is required." };
  const type = asType(form.type);
  if (!type) return { ok: false, error: "Choose a memory type." };
  const scope = asScope(form.scope);
  if (!scope) return { ok: false, error: "Choose a scope." };
  const repo = form.repo.trim();
  const branch = form.branch.trim();
  if (scope === "global" && (repo || branch)) {
    return { ok: false, error: "Global memories carry no repo or branch." };
  }
  if (scope !== "global" && !repo) return { ok: false, error: "Repo is required unless the scope is global." };
  if (scope === "branch" && !branch) return { ok: false, error: "Branch is required when the scope is branch." };
  if (scope === "repo" && branch) return { ok: false, error: "Branch is only allowed when the scope is branch." };

  let validUntil: string | null = null;
  if (form.validUntil.trim()) {
    const parsed = new Date(form.validUntil);
    if (Number.isNaN(parsed.getTime())) return { ok: false, error: "Expiry is not a valid date." };
    if (parsed.getTime() <= now.getTime()) return { ok: false, error: "Expiry must be in the future." };
    validUntil = parsed.toISOString();
  }

  const body: MemoryCreateBody = {
    content,
    type,
    scope,
    repo: scope === "global" ? null : repo,
    branch: scope === "branch" ? branch : null,
    pinned: form.pinned,
    valid_until: validUntil,
    file_paths: parseFilePaths(form.filePaths),
    git_commit: form.gitCommit.trim() || null,
    cues: parsePhrases(form.cues),
    avoid_when: parsePhrases(form.avoidWhen),
    on_failure_only: form.onFailureOnly,
    confidence: 0.85,
  };
  return { ok: true, body };
}

/** The pinned value a Pin/Unpin toggle should send. */
export function toggledPinned(pinned: boolean): boolean {
  return !pinned;
}

export function pinLabel(pinned: boolean): "Pin" | "Unpin" {
  return pinned ? "Unpin" : "Pin";
}
