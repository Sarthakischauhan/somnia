import type { ProfileSection } from "@/lib/api/types";

export interface LearningPatchBody {
  content?: string;
  section?: ProfileSection;
  section_pinned?: boolean;
}

export interface LearningEdit {
  content: string;
  section: ProfileSection;
  unpin?: boolean;
}

export function learningPatchBody(
  original: { content: string; section: ProfileSection },
  edit: LearningEdit,
): LearningPatchBody {
  const content = edit.content.trim();
  if (!content) throw new Error("content is required");
  const body: LearningPatchBody = {};
  if (content !== original.content) body.content = content;
  if (edit.unpin) {
    body.section_pinned = false;
  } else if (edit.section !== original.section) {
    body.section = edit.section;
  }
  return body;
}
