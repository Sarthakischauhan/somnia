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
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  function save() {
    setError(null);
    startTransition(async () => {
      try {
        await editLearning(learning.id, { content, section });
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
          <Select value={section} onValueChange={(value) => value && setSection(value as ProfileSection)}>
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
