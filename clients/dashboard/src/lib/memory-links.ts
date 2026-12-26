/** Linked memories for a detail page, derived from conflict records the API already returns. */

import type { ConflictView, Memory } from "@/lib/api/types";

export interface LinkedMemory {
  memory: Memory;
  conflictId: string;
  outcome: ConflictView["conflict"]["outcome"];
  status: ConflictView["conflict"]["status"];
  rationale: string;
  resolution: ConflictView["conflict"]["resolution"];
}

function otherSide(view: ConflictView, memoryId: string): Memory | null {
  if (view.existing.id === memoryId) return view.candidate;
  if (view.candidate.id === memoryId) return view.existing;
  return null;
}

function collect(memoryId: string, views: ConflictView[], outcome: LinkedMemory["outcome"]): LinkedMemory[] {
  const seen = new Set<string>();
  const linked: LinkedMemory[] = [];
  for (const view of views) {
    if (view.conflict.outcome !== outcome) continue;
    const other = otherSide(view, memoryId);
    if (!other || other.id === memoryId || seen.has(other.id)) continue;
    seen.add(other.id);
    linked.push({
      memory: other,
      conflictId: view.conflict.id,
      outcome: view.conflict.outcome,
      status: view.conflict.status,
      rationale: view.conflict.rationale,
      resolution: view.conflict.resolution,
    });
  }
  return linked;
}

/** Memories dreaming kept alongside this one (coexist), one entry per neighbour. */
export function coexistLinks(memoryId: string, views: ConflictView[]): LinkedMemory[] {
  return collect(memoryId, views, "coexist");
}

/** Open or resolved disputes that name this memory, with the other side as context. */
export function conflictContext(memoryId: string, views: ConflictView[]): LinkedMemory[] {
  return collect(memoryId, views, "flagged");
}

export function linkLabel(link: LinkedMemory): string {
  if (link.outcome === "coexist") return link.status === "open" ? "coexists" : "coexists · resolved";
  return link.status === "open" ? "disputed · open" : "disputed · resolved";
}
