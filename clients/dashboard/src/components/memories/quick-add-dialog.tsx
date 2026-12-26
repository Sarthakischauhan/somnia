"use client";

import { Plus } from "lucide-react";
import { useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { createMemory } from "@/lib/memory-control-actions";
import { buildQuickAdd, CREATE_MEMORY_SCOPES, CREATE_MEMORY_TYPES, type QuickAddForm } from "@/lib/memory-create";

const EMPTY: QuickAddForm = {
  content: "",
  type: "fact",
  scope: "repo",
  repo: "",
  branch: "",
  pinned: false,
  validUntil: "",
  filePaths: "",
  gitCommit: "",
  cues: "",
  avoidWhen: "",
  onFailureOnly: false,
};

export function QuickAddDialog({ repos }: { repos: string[] }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<QuickAddForm>(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  function set<K extends keyof QuickAddForm>(key: K, value: QuickAddForm[K]) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  function close() {
    setOpen(false);
    setForm(EMPTY);
    setError(null);
  }

  function save() {
    const built = buildQuickAdd(form);
    if (!built.ok) {
      setError(built.error);
      return;
    }
    setError(null);
    startTransition(async () => {
      try {
        const problem = await createMemory(form);
        if (problem) setError(problem);
        else close();
      } catch {
        setError("Could not add the memory. Refresh and try again.");
      }
    });
  }

  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)}>
        <Plus /> Quick add
      </Button>
      <Dialog open={open} onOpenChange={(next) => !next && close()}>
        <DialogContent className="rounded-md sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Quick add memory</DialogTitle>
            <DialogDescription>Saved directly, without waiting for a dream. An exact duplicate is refreshed instead.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-1.5">
            <Label htmlFor="quick-add-content">Content</Label>
            <Textarea id="quick-add-content" value={form.content} onChange={(event) => set("content", event.target.value)} />
          </div>
          <div className="flex flex-wrap gap-3">
            <div className="grid gap-1.5">
              <Label>Type</Label>
              <Select value={form.type} onValueChange={(value) => value && set("type", value)}>
                <SelectTrigger className="w-36">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CREATE_MEMORY_TYPES.map((option) => (
                    <SelectItem key={option} value={option}>
                      {option}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1.5">
              <Label>Scope</Label>
              <Select value={form.scope} onValueChange={(value) => value && set("scope", value)}>
                <SelectTrigger className="w-32">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CREATE_MEMORY_SCOPES.map((option) => (
                    <SelectItem key={option} value={option}>
                      {option}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          {form.scope !== "global" && (
            <div className="flex flex-wrap gap-3">
              <div className="grid flex-1 gap-1.5">
                <Label htmlFor="quick-add-repo">Repo</Label>
                <Input id="quick-add-repo" list="quick-add-repos" value={form.repo} onChange={(event) => set("repo", event.target.value)} />
                <datalist id="quick-add-repos">
                  {repos.map((repo) => (
                    <option key={repo} value={repo} />
                  ))}
                </datalist>
              </div>
              {form.scope === "branch" && (
                <div className="grid flex-1 gap-1.5">
                  <Label htmlFor="quick-add-branch">Branch</Label>
                  <Input id="quick-add-branch" value={form.branch} onChange={(event) => set("branch", event.target.value)} />
                </div>
              )}
            </div>
          )}
          <div className="flex flex-wrap gap-3">
            <div className="grid flex-1 gap-1.5">
              <Label htmlFor="quick-add-expiry">Expires (optional)</Label>
              <Input id="quick-add-expiry" type="datetime-local" value={form.validUntil} onChange={(event) => set("validUntil", event.target.value)} />
            </div>
            <div className="grid flex-1 gap-1.5">
              <Label htmlFor="quick-add-commit">Git commit (optional)</Label>
              <Input id="quick-add-commit" className="font-mono" value={form.gitCommit} onChange={(event) => set("gitCommit", event.target.value)} />
            </div>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="quick-add-files">File paths (optional, comma or newline separated)</Label>
            <Textarea id="quick-add-files" className="font-mono text-xs" value={form.filePaths} onChange={(event) => set("filePaths", event.target.value)} />
          </div>
          <div className="flex flex-wrap gap-3">
            <div className="grid flex-1 gap-1.5">
              <Label htmlFor="quick-add-cues">Retrieval cues (optional)</Label>
              <Input id="quick-add-cues" placeholder="e.g. pytest import error, venv drift" value={form.cues} onChange={(event) => set("cues", event.target.value)} />
            </div>
            <div className="grid flex-1 gap-1.5">
              <Label htmlFor="quick-add-avoid">Avoid when (optional)</Label>
              <Input id="quick-add-avoid" placeholder="e.g. running in docker" value={form.avoidWhen} onChange={(event) => set("avoidWhen", event.target.value)} />
            </div>
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.pinned} onChange={(event) => set("pinned", event.target.checked)} />
            Pin this memory so dreaming never decays or silently replaces it
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.onFailureOnly} onChange={(event) => set("onFailureOnly", event.target.checked)} />
            On failure only (surface only via test-failure fallback recall)
          </label>
          {error && <p className="text-sm text-destructive">{error}</p>}
          <DialogFooter className="rounded-b-md">
            <Button variant="outline" onClick={close}>
              Cancel
            </Button>
            <Button onClick={save} disabled={pending}>
              Add
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
