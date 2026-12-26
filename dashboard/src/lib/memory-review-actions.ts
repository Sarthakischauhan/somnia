"use server";

import { revalidatePath } from "next/cache";

import { somnia, unwrap } from "@/lib/api/client";
import { stalenessRepo } from "@/lib/memory-provenance";

function refreshMemories(memoryId: string) {
  revalidatePath("/memories");
  revalidatePath(`/memories/${memoryId}`);
}

/** Marks the memory verified, which clears any stale mark. */
export async function verifyMemory(memoryId: string, repo: string | null): Promise<void> {
  const api = await somnia();
  const result = unwrap(
    await api.POST("/v1/memories/staleness", {
      body: { repo: stalenessRepo(repo), checks: [{ memory_id: memoryId, status: "verified" }] },
    }),
  );
  if (result.updated.length === 0) throw new Error("memory could not be verified");
  refreshMemories(memoryId);
}

/** Archives the memory and retires the profile entries it backs. Nothing is deleted. */
export async function forgetMemory(memoryId: string): Promise<void> {
  const api = await somnia();
  unwrap(await api.POST("/v1/memories/{memory_id}/forget", { params: { path: { memory_id: memoryId } } }));
  refreshMemories(memoryId);
}
