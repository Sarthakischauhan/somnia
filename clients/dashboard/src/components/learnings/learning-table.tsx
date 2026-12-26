"use client";

import { ArchiveRestore, Pencil, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState, useTransition } from "react";

import { MergeDialog } from "@/components/data-table/merge-dialog";
import { SortHeader, type SortState } from "@/components/data-table/sort-header";
import { LearningEditDialog } from "@/components/learnings/learning-edit-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { type Learning, PROFILE_SECTIONS } from "@/lib/api/types";
import { mergeLearnings, setLearningsRetired } from "@/lib/curation-actions";
import { formatDateTime, shortId } from "@/lib/format";

const SECTION_TITLES = new Map(PROFILE_SECTIONS.map((s) => [s.key, s.title]));

function Source({ learning }: { learning: Learning }) {
  if (learning.source_memory_id) {
    return (
      <Link href={`/memories/${learning.source_memory_id}`} className="font-mono text-xs hover:underline">
        memory {shortId(learning.source_memory_id)}
      </Link>
    );
  }
  return <span className="font-mono text-xs">checkpoint {shortId(learning.source_checkpoint_id ?? "")}</span>;
}

export function LearningTable({ items, sort }: { items: Learning[]; sort: SortState }) {
  const [selected, setSelected] = useState<string[]>([]);
  const [editing, setEditing] = useState<Learning | null>(null);
  const [merging, setMerging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const chosen = items.filter((l) => selected.includes(l.id));
  const sameRepo = new Set(chosen.map((l) => l.repo)).size === 1;
  const selectable = items.filter((l) => !l.retired_at);

  function toggle(id: string) {
    setSelected((current) => (current.includes(id) ? current.filter((x) => x !== id) : [...current, id]));
  }

  function setRetired(ids: string[], retired: boolean) {
    setError(null);
    startTransition(async () => {
      try {
        await setLearningsRetired(ids, retired);
        setSelected((current) => current.filter((id) => !ids.includes(id)));
      } catch {
        setError("Could not update. Refresh and try again.");
      }
    });
  }

  return (
    <div className="space-y-3">
      <div className="flex min-h-8 flex-wrap items-center gap-2 text-sm">
        {chosen.length === 0 ? (
          <span className="text-muted-foreground">Select learnings from one repo to merge duplicates or retire them.</span>
        ) : (
          <>
            <span className="tabular-nums">{chosen.length} selected</span>
            <Button size="sm" variant="outline" disabled={chosen.length < 2 || !sameRepo || pending} onClick={() => setMerging(true)}>
              Merge
            </Button>
            <Button size="sm" variant="outline" disabled={pending} onClick={() => setRetired(chosen.map((l) => l.id), true)}>
              Retire
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setSelected([])}>
              Clear
            </Button>
            {!sameRepo && <span className="text-muted-foreground">Merging needs learnings from a single repo.</span>}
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
                  aria-label="Select all active learnings"
                  checked={selectable.length > 0 && selectable.every((l) => selected.includes(l.id))}
                  onChange={(event) => setSelected(event.target.checked ? selectable.map((l) => l.id) : [])}
                />
              </TableHead>
              <SortHeader label="Section" column="section" state={sort} />
              <TableHead className="w-[42%]">Learning</TableHead>
              <SortHeader label="Repo" column="repo" state={sort} />
              <SortHeader label="Confidence" column="confidence" state={sort} className="text-right" />
              <TableHead>Source</TableHead>
              <SortHeader label="Updated" column="updated_at" state={sort} />
              <TableHead className="w-16" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((learning) => (
              <TableRow key={learning.id} data-state={selected.includes(learning.id) ? "selected" : undefined} className={learning.retired_at ? "text-muted-foreground" : undefined}>
                <TableCell>
                  <input type="checkbox" aria-label="Select learning" disabled={Boolean(learning.retired_at)} checked={selected.includes(learning.id)} onChange={() => toggle(learning.id)} />
                </TableCell>
                <TableCell>
                  <span className="inline-flex items-center gap-1.5">
                    {SECTION_TITLES.get(learning.section) ?? learning.section}
                    {learning.section_pinned && <Badge variant="outline">pinned</Badge>}
                  </span>
                </TableCell>
                <TableCell className="whitespace-normal">
                  {learning.content}
                  {learning.retired_at && <Badge variant="outline" className="ml-2">retired</Badge>}
                </TableCell>
                <TableCell className="text-muted-foreground">{learning.repo}</TableCell>
                <TableCell className="text-right tabular-nums">{learning.confidence.toFixed(2)}</TableCell>
                <TableCell>
                  <Source learning={learning} />
                  <span className="block text-xs text-muted-foreground">
                    {learning.source_session_ids.length} session{learning.source_session_ids.length === 1 ? "" : "s"}
                  </span>
                </TableCell>
                <TableCell className="text-muted-foreground">{formatDateTime(learning.updated_at)}</TableCell>
                <TableCell>
                  <div className="flex justify-end gap-1">
                    <Button size="icon-sm" variant="ghost" aria-label="Edit learning" disabled={Boolean(learning.retired_at)} onClick={() => setEditing(learning)}>
                      <Pencil />
                    </Button>
                    {learning.retired_at ? (
                      <Button size="icon-sm" variant="ghost" aria-label="Restore learning" disabled={pending} onClick={() => setRetired([learning.id], false)}>
                        <ArchiveRestore />
                      </Button>
                    ) : (
                      <Button size="icon-sm" variant="ghost" aria-label="Retire learning" disabled={pending} onClick={() => setRetired([learning.id], true)}>
                        <Trash2 />
                      </Button>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            ))}
            {items.length === 0 && (
              <TableRow>
                <TableCell colSpan={8} className="text-center text-muted-foreground">
                  No learnings match these filters. Profiles are built on the next dream.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      {editing && <LearningEditDialog key={editing.id} learning={editing} onClose={() => setEditing(null)} />}
      <MergeDialog
        open={merging}
        onOpenChange={setMerging}
        noun="learning"
        plural="learnings"
        allowRewrite={false}
        items={chosen.map((l) => ({ id: l.id, content: l.content, detail: `${SECTION_TITLES.get(l.section) ?? l.section} · ${l.repo} · confidence ${l.confidence.toFixed(2)}` }))}
        onMerge={async (keepId, mergeIds) => {
          await mergeLearnings(keepId, mergeIds);
          setSelected([]);
        }}
      />
    </div>
  );
}
