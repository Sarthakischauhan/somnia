"use client";

import { useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { MEMORY_TYPES, type Memory, type MemoryType } from "@/lib/api/types";
import { editMemory } from "@/lib/curation-actions";
import { parsePhrases } from "@/lib/memory-create";

export function MemoryEditDialog({ memory, onClose }: { memory: Memory; onClose: () => void }) {
  const [content, setContent] = useState(memory.content);
  const [type, setType] = useState<MemoryType>(memory.type);
  const [confidence, setConfidence] = useState(memory.confidence.toFixed(2));
  const [cues, setCues] = useState(memory.cues.join(", "));
  const [avoidWhen, setAvoidWhen] = useState(memory.avoid_when.join(", "));
  const [onFailureOnly, setOnFailureOnly] = useState(memory.on_failure_only);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  function save() {
    setError(null);
    startTransition(async () => {
      try {
        await editMemory(memory.id, {
          content,
          type,
          confidence: Number(confidence),
          cues: parsePhrases(cues),
          avoid_when: parsePhrases(avoidWhen),
          on_failure_only: onFailureOnly,
        });
        onClose();
      } catch {
        setError("Could not save. Wording is required and confidence must be between 0 and 1.");
      }
    });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="rounded-md sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Edit memory</DialogTitle>
          <DialogDescription>New wording is re-embedded, so retrieval uses it right away.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-1.5">
          <Label htmlFor="memory-content">Content</Label>
          <Textarea id="memory-content" value={content} onChange={(event) => setContent(event.target.value)} />
        </div>
        <div className="flex gap-3">
          <div className="grid gap-1.5">
            <Label>Type</Label>
            <Select value={type} onValueChange={(value) => value && setType(value as MemoryType)}>
              <SelectTrigger className="w-36">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {MEMORY_TYPES.map((option) => (
                  <SelectItem key={option} value={option}>
                    {option}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="memory-confidence">Confidence</Label>
            <Input id="memory-confidence" type="number" min={0} max={1} step={0.05} className="w-28" value={confidence} onChange={(event) => setConfidence(event.target.value)} />
          </div>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="memory-cues">Retrieval cues (comma or newline separated)</Label>
          <Input id="memory-cues" value={cues} onChange={(event) => setCues(event.target.value)} />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="memory-avoid">Avoid when (comma or newline separated)</Label>
          <Input id="memory-avoid" value={avoidWhen} onChange={(event) => setAvoidWhen(event.target.value)} />
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={onFailureOnly} onChange={(event) => setOnFailureOnly(event.target.checked)} />
          On failure only (repair procedure)
        </label>
        {error && <p className="text-sm text-destructive">{error}</p>}
        <DialogFooter className="rounded-b-md">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={save} disabled={pending}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
