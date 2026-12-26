"use server";

import { revalidatePath } from "next/cache";

import { type MemoryType, type ProfileSection, somnia, unwrap } from "@/lib/api/client";
import { type LearningEdit, learningPatchBody } from "@/lib/learning-edit";

export interface MemoryEdit {
  content: string;
  type: MemoryType;
  confidence: number;
  cues?: string[];
  avoid_when?: string[];
  on_failure_only?: boolean;
}

function refreshMemories(memoryId?: string) {
  revalidatePath("/memories");
  revalidatePath("/project");
  if (memoryId) revalidatePath(`/memories/${memoryId}`);
}

export async function editMemory(memoryId: string, edit: MemoryEdit): Promise<void> {
  const content = edit.content.trim();
  if (!content) throw new Error("content is required");
  if (!Number.isFinite(edit.confidence) || edit.confidence < 0 || edit.confidence > 1) {
    throw new Error("confidence must be between 0 and 1");
  }
  const api = await somnia();
  unwrap(
    await api.PATCH("/v1/memories/{memory_id}", {
      params: { path: { memory_id: memoryId } },
      body: {
        content,
        type: edit.type,
        confidence: edit.confidence,
        cues: edit.cues,
        avoid_when: edit.avoid_when,
        on_failure_only: edit.on_failure_only,
      },
    }),
  );
  refreshMemories(memoryId);
}

export async function archiveMemories(memoryIds: string[]): Promise<void> {
  const api = await somnia();
  for (const memoryId of memoryIds) {
    unwrap(await api.DELETE("/v1/memories/{memory_id}", { params: { path: { memory_id: memoryId } } }));
  }
  refreshMemories();
}

export async function mergeMemories(keepId: string, mergeIds: string[], content: string | null): Promise<void> {
  const api = await somnia();
  unwrap(
    await api.POST("/v1/memories/merge", {
      body: { keep_id: keepId, merge_ids: mergeIds, content: content?.trim() || null },
    }),
  );
  refreshMemories(keepId);
}

export async function editLearning(
  entryId: string,
  original: { content: string; section: ProfileSection },
  edit: LearningEdit,
): Promise<void> {
  const body = learningPatchBody(original, edit);
  if (Object.keys(body).length === 0) return;
  const api = await somnia();
  unwrap(
    await api.PATCH("/v1/project-learnings/{entry_id}", {
      params: { path: { entry_id: entryId } },
      body,
    }),
  );
  refreshMemories();
}

export async function setLearningsRetired(entryIds: string[], retired: boolean): Promise<void> {
  const api = await somnia();
  for (const entryId of entryIds) {
    unwrap(
      await api.PATCH("/v1/project-learnings/{entry_id}", {
        params: { path: { entry_id: entryId } },
        body: { retired },
      }),
    );
  }
  refreshMemories();
}

export async function mergeLearnings(keepId: string, mergeIds: string[]): Promise<void> {
  const api = await somnia();
  unwrap(await api.POST("/v1/project-learnings/merge", { body: { keep_id: keepId, merge_ids: mergeIds } }));
  refreshMemories();
}
