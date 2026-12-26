import "server-only";

import { createSomniaClient } from "@somnia/api";
import { redirect } from "next/navigation";

import { authErrorPath } from "@/lib/auth-errors";
import { getSomniaApiUrl } from "@/lib/env";
import { requireSession } from "@/lib/supabase/session";

export {
  ApiError,
  LEARNING_SORTS,
  MEMORY_SCOPES,
  MEMORY_SORTS,
  MEMORY_TYPES,
  PROFILE_SECTIONS,
  unwrap,
} from "@somnia/api";
export type {
  Checkpoint,
  ConflictView,
  CreatedDevice,
  Device,
  DreamRun,
  DreamSchedule,
  Learning,
  LearningPage,
  LearningSort,
  Memory,
  MemoryDetail,
  MemoryPage,
  MemoryScope,
  MemorySort,
  MemoryType,
  ProfileEntry,
  ProfileSection,
  ProjectProfile,
  RepoBranch,
  Resolution,
  Schemas,
  SimilarMemory,
  SortOrder,
  TaskQueue,
} from "@somnia/api";

export async function somnia() {
  const { token } = await requireSession();
  const apiUrl = getSomniaApiUrl();
  if (!apiUrl) redirect(authErrorPath("configuration"));

  return createSomniaClient({
    baseUrl: apiUrl,
    token,
    middleware: [
      {
        async onResponse({ response }) {
          if (response.status === 401) {
            const detail = await response.clone().text();
            console.error(
              `Somnia API auth failed: segments=${token.split(".").length} length=${token.length} body=${detail.slice(0, 300)}`
            );
            redirect(authErrorPath("api-session"));
          }
          if (response.status === 403) redirect(authErrorPath("forbidden"));
        },
      },
    ],
  });
}
