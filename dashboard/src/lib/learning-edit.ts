import type { ProfileSection } from "@/lib/api/types";

/** The PATCH body for a learning edit. */
export interface LearningPatchBody {
  content?: string;
  section?: ProfileSection;
  section_pinned?: boolean;
}

export interface LearningEdit {
  content: string;
  section: ProfileSection;
  /** Unpin the section so the next profile rebuild classifies it again. */
  unpin?: boolean;
}

/**
 * Builds the PATCH body. The section is sent only when the user changed it, because sending a
 * section pins it; saving new wording alone must leave the pin as it was. Unpinning sends
 * section_pinned: false and never a section.
 */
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
