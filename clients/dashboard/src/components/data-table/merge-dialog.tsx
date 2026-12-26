"use client";

import { useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

export interface MergeItem {
  id: string;
  content: string;
  detail: string;
}

/** Pick which selected item survives a merge; the rest are superseded (memories) or retired (learnings). */
export function MergeDialog(props: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  items: MergeItem[];
  noun: string;
  plural: string;
  allowRewrite: boolean;
  onMerge: (keepId: string, mergeIds: string[], content: string | null) => Promise<void>;
}) {
  const [keepId, setKeepId] = useState<string | null>(null);
  const [content, setContent] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const keeper = props.items.find((item) => item.id === keepId) ?? props.items[0];

  function submit() {
    if (!keeper) return;
    setError(null);
    startTransition(async () => {
      try {
        const rest = props.items.filter((item) => item.id !== keeper.id).map((item) => item.id);
        await props.onMerge(keeper.id, rest, props.allowRewrite && content.trim() ? content : null);
        props.onOpenChange(false);
        setContent("");
        setKeepId(null);
      } catch {
        setError(`Could not merge. Every ${props.noun} must still be active and yours.`);
      }
    });
  }

  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      <DialogContent className="rounded-md sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Merge {props.items.length} {props.plural}</DialogTitle>
          <DialogDescription>
            Keep one. The others are folded into it and stop being served; nothing is deleted.
          </DialogDescription>
        </DialogHeader>
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">Keep</legend>
          {props.items.map((item) => (
            <label key={item.id} className="flex cursor-pointer items-start gap-2 rounded-md border p-2 text-sm has-checked:border-ring">
              <input type="radio" name="keep" className="mt-1" checked={keeper?.id === item.id} onChange={() => setKeepId(item.id)} />
              <span className="grid gap-0.5">
                <span>{item.content}</span>
                <span className="text-xs text-muted-foreground">{item.detail}</span>
              </span>
            </label>
          ))}
        </fieldset>
        {props.allowRewrite && (
          <div className="grid gap-1.5">
            <Label htmlFor="merge-content">Merged wording (optional)</Label>
            <Textarea id="merge-content" value={content} placeholder={keeper?.content} onChange={(event) => setContent(event.target.value)} />
          </div>
        )}
        {error && <p className="text-sm text-destructive">{error}</p>}
        <DialogFooter className="rounded-b-md">
          <Button variant="outline" onClick={() => props.onOpenChange(false)}>Cancel</Button>
          <Button onClick={submit} disabled={pending || !keeper}>Merge</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
