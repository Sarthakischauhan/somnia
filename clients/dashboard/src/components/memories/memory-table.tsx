"use client";

import { Archive, CheckCheck, Pencil, Pin, PinOff } from "lucide-react";
import Link from "next/link";
import { useState, useTransition } from "react";

import { MergeDialog } from "@/components/data-table/merge-dialog";
import { SortHeader, type SortState } from "@/components/data-table/sort-header";
import { MemoryStatusBadge } from "@/components/memory-badges";
import { MemoryEditDialog } from "@/components/memories/memory-edit-dialog";
import { ProvenanceChips } from "@/components/memories/provenance-chips";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Memory } from "@/lib/api/types";
import { archiveMemories, mergeMemories } from "@/lib/curation-actions";
import { setPinned } from "@/lib/memory-control-actions";
import { canVerify } from "@/lib/memory-provenance";
import { forgetMemory, verifyMemory } from "@/lib/memory-review-actions";
import { pinLabel, toggledPinned } from "@/lib/memory-create";
import { formatDateTime } from "@/lib/format";

function isActive(memory: Memory): boolean {
  return !memory.archived_at && !memory.superseded_by;
}

function where(memory: Memory): string {
  if (!memory.repo) return "global";
  return memory.branch ? `${memory.repo} @ ${memory.branch}` : memory.repo;
}

export function MemoryTable({ items, sort }: { items: Memory[]; sort: SortState }) {
  const [selected, setSelected] = useState<string[]>([]);
  const [editing, setEditing] = useState<Memory | null>(null);
  const [merging, setMerging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const visible = new Set(items.map((m) => m.id));
  const chosen = items.filter((m) => selected.includes(m.id) && visible.has(m.id));
  const selectable = items.filter(isActive);

  function toggle(id: string) {
    setSelected((current) => (current.includes(id) ? current.filter((x) => x !== id) : [...current, id]));
  }

  function pin(memory: Memory) {
    setError(null);
    startTransition(async () => {
      try {
        await setPinned(memory.id, toggledPinned(memory.pinned));
      } catch {
        setError("Could not change the pin. Refresh and try again.");
      }
    });
  }

  function verify(memory: Memory) {
    setError(null);
    startTransition(async () => {
      try {
        await verifyMemory(memory.id, memory.repo);
      } catch {
        setError("Could not mark the memory verified. Refresh and try again.");
      }
    });
  }

  function forget(memory: Memory) {
    setError(null);
    startTransition(async () => {
      try {
        await forgetMemory(memory.id);
      } catch {
        setError("Could not archive. Refresh and try again.");
      }
    });
  }

  function archive(ids: string[]) {
    setError(null);
    startTransition(async () => {
      try {
        await archiveMemories(ids);
        setSelected((current) => current.filter((id) => !ids.includes(id)));
      } catch {
        setError("Could not archive. Refresh and try again.");
      }
    });
  }

  return (
    <div className="space-y-3">
      <div className="flex min-h-8 flex-wrap items-center gap-2 text-sm">
        {chosen.length === 0 ? (
          <span className="text-muted-foreground">Select active memories to merge duplicates or archive them.</span>
        ) : (
          <>
            <span className="tabular-nums">{chosen.length} selected</span>
            <Button size="sm" variant="outline" disabled={chosen.length < 2 || pending} onClick={() => setMerging(true)}>
              Merge
            </Button>
            <Button size="sm" variant="outline" disabled={pending} onClick={() => archive(chosen.map((m) => m.id))}>
              Archive
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setSelected([])}>
              Clear
            </Button>
          </>
        )}
        {error && <span className="text-destructive">{error}</span>}
      </div>
      <div className="rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-8">
                <input
                  type="checkbox"
                  aria-label="Select all active memories"
                  checked={selectable.length > 0 && selectable.every((m) => selected.includes(m.id))}
                  onChange={(event) => setSelected(event.target.checked ? selectable.map((m) => m.id) : [])}
                />
              </TableHead>
              <TableHead className="w-[40%]">Content</TableHead>
              <SortHeader label="Type" column="type" state={sort} />
              <SortHeader label="Scope" column="scope" state={sort} />
              <TableHead>Where</TableHead>
              <SortHeader label="Confidence" column="confidence" state={sort} className="text-right" />
              <SortHeader label="Uses" column="use_count" state={sort} className="text-right" />
              <TableHead>Status</TableHead>
              <SortHeader label="Updated" column="updated_at" state={sort} />
              <TableHead className="w-28" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((memory) => (
              <TableRow key={memory.id} data-state={selected.includes(memory.id) ? "selected" : undefined}>
                <TableCell>
                  <input type="checkbox" aria-label="Select memory" disabled={!isActive(memory)} checked={selected.includes(memory.id)} onChange={() => toggle(memory.id)} />
                </TableCell>
                <TableCell className="whitespace-normal">
                  <Link href={`/memories/${memory.id}`} className="hover:underline">
                    {memory.content}
                  </Link>
                  <ProvenanceChips memory={memory} />
                  {memory.pinned && (
                    <span className="ml-2 inline-flex items-center gap-1 align-middle text-xs text-muted-foreground">
                      <Pin className="size-3" /> pinned
                    </span>
                  )}
                </TableCell>
                <TableCell>
                  <Badge variant="outline">{memory.type}</Badge>
                </TableCell>
                <TableCell>{memory.scope}</TableCell>
                <TableCell className="text-muted-foreground">{where(memory)}</TableCell>
                <TableCell className="text-right tabular-nums">{memory.confidence.toFixed(2)}</TableCell>
                <TableCell className="text-right tabular-nums">{memory.use_count}</TableCell>
                <TableCell>
                  <MemoryStatusBadge memory={memory} />
                </TableCell>
                <TableCell className="text-muted-foreground">{formatDateTime(memory.updated_at)}</TableCell>
                <TableCell>
                  <div className="flex justify-end gap-1">
                    <Button
                      size="icon-sm"
                      variant="ghost"
                      aria-label={`${pinLabel(memory.pinned)} memory`}
                      title={pinLabel(memory.pinned)}
                      disabled={!isActive(memory) || pending}
                      onClick={() => pin(memory)}
                    >
                      {memory.pinned ? <PinOff /> : <Pin />}
                    </Button>
                    <Button size="icon-sm" variant="ghost" aria-label="Edit memory" disabled={!isActive(memory)} onClick={() => setEditing(memory)}>
                      <Pencil />
                    </Button>
                    <Button size="icon-sm" variant="ghost" aria-label="Mark memory verified" title="Mark verified" disabled={!canVerify(memory) || pending} onClick={() => verify(memory)}>
                      <CheckCheck />
                    </Button>
                    <Button size="icon-sm" variant="ghost" aria-label="Archive memory" title="Archive (forget)" disabled={!isActive(memory) || pending} onClick={() => forget(memory)}>
                      <Archive />
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
            ))}
            {items.length === 0 && (
              <TableRow>
                <TableCell colSpan={10} className="text-center text-muted-foreground">
                  No memories match these filters.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      {editing && <MemoryEditDialog key={editing.id} memory={editing} onClose={() => setEditing(null)} />}
      <MergeDialog
        open={merging}
        onOpenChange={setMerging}
        noun="memory"
        plural="memories"
        allowRewrite
        items={chosen.map((m) => ({ id: m.id, content: m.content, detail: `${m.type} · ${where(m)} · confidence ${m.confidence.toFixed(2)} · ${m.use_count} uses` }))}
        onMerge={async (keepId, mergeIds, content) => {
          await mergeMemories(keepId, mergeIds, content);
          setSelected([]);
        }}
      />
    </div>
  );
}
