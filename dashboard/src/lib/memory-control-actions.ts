"use server";

import { revalidatePath } from "next/cache";

import { somnia, unwrap } from "@/lib/api/client";
import { buildQuickAdd, type QuickAddForm } from "@/lib/memory-create";

function refreshMemories(memoryId?: string) {
  revalidatePath("/memories");
  if (memoryId) revalidatePath(`/memories/${memoryId}`);
}

/** Creates a memory from the Quick Add dialog. Returns an error message, or null on success. */
export async function createMemory(form: QuickAddForm): Promise<string | null> {
  const built = buildQuickAdd(form);
  if (!built.ok) return built.error;
  const api = await somnia();
  const result = await api.POST("/v1/memories", { body: built.body });
  if (result.data === undefined) return `Could not add the memory (${result.response.status}).`;
  refreshMemories(result.data.id);
  return null;
}

export async function setPinned(memoryId: string, pinned: boolean): Promise<void> {
  const api = await somnia();
  unwrap(
    await api.PATCH("/v1/memories/{memory_id}", {
      params: { path: { memory_id: memoryId } },
      body: { pinned },
    }),
  );
  refreshMemories(memoryId);
}
