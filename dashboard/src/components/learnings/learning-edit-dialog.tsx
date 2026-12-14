"use client";

import { useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { type Learning, PROFILE_SECTIONS, type ProfileSection } from "@/lib/api/types";
import { editLearning } from "@/lib/curation-actions";

export function LearningEditDialog({ learning, onClose }: { learning: Learning; onClose: () => void }) {
  const [content, setContent] = useState(learning.content);
  const [section, setSection] = useState<ProfileSection>(learning.section);
  const [unpin, setUnpin] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const sectionChanged = section !== learning.section;

  function save() {
    setError(null);
    startTransition(async () => {
      try {
        await editLearning(
          learning.id,
          { content: learning.content, section: learning.section },
          { content, section, unpin },
        );
        onClose();
      } catch {
        setError("Could not save. Wording is required.");
      }
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="rounded-md sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Edit learning</DialogTitle>
          <DialogDescription>
            {learning.source_memory_id
              ? "The wording is saved on its memory, so retrieval and the next profile rebuild use it. A section you pick stays pinned."
              : "Open work from a checkpoint is replaced when that branch records a newer checkpoint."}
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-1.5">
          <Label htmlFor="learning-content">Content</Label>
          <Textarea id="learning-content" value={content} onChange={(event) => setContent(event.target.value)} />
        </div>
        <div className="grid gap-1.5">
          <Label>Section</Label>
          <Select
            value={section}
            onValueChange={(value) => {
              if (!value) return;
              setSection(value as ProfileSection);
              setUnpin(false);
            }}
          >
            <SelectTrigger className="w-48">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PROFILE_SECTIONS.map((option) => (
                <SelectItem key={option.key} value={option.key}>
                  {option.title}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {learning.section_pinned && !sectionChanged && (
            <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              {unpin ? (
                <>
                  <span>The section will be unpinned; the next profile rebuild classifies it again.</span>
                  <Button size="sm" variant="ghost" onClick={() => setUnpin(false)}>
                    Keep pinned
                  </Button>
                </>
              ) : (
                <>
                  <span>This section is pinned.</span>
                  <Button size="sm" variant="outline" onClick={() => setUnpin(true)}>
                    Unpin section
                  </Button>
                </>
              )}
            </div>
          )}
        </div>
        {error && <p className="text-sm text-destructive">{error}</p>}
        <DialogFooter className="rounded-b-md">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={save} disabled={pending}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
