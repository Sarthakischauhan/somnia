import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import Link from "next/link";

import { TableHead } from "@/components/ui/table";
import type { SortOrder } from "@/lib/api/types";

export interface SortState {
  path: string;
  params: Record<string, string>;
  sort: string;
  order: SortOrder;
}

/** A column header that links to the same page sorted by this column (toggling direction). */
export function SortHeader({ label, column, state, className }: { label: string; column: string; state: SortState; className?: string }) {
  const active = state.sort === column;
  const next = new URLSearchParams(state.params);
  next.set("sort", column);
  next.set("order", active && state.order === "desc" ? "asc" : "desc");
  next.delete("offset");
  const Icon = !active ? ArrowUpDown : state.order === "asc" ? ArrowUp : ArrowDown;
  return (
    <TableHead className={className} aria-sort={active ? (state.order === "asc" ? "ascending" : "descending") : "none"}>
      <Link href={`${state.path}?${next.toString()}`} className="inline-flex items-center gap-1 hover:text-foreground">
        {label}
        <Icon className={active ? "size-3.5" : "size-3.5 opacity-40"} />
      </Link>
    </TableHead>
  );
}

/** Previous/next links over offset-paged results. */
export function Pager({ state, offset, limit, total }: { state: SortState; offset: number; limit: number; total: number }) {
  if (total <= limit) return null;
  function href(nextOffset: number) {
    const next = new URLSearchParams(state.params);
    if (nextOffset > 0) next.set("offset", String(nextOffset));
    else next.delete("offset");
    const query = next.toString();
    return query ? `${state.path}?${query}` : state.path;
  }
  const end = Math.min(offset + limit, total);
  return (
    <div className="flex items-center justify-end gap-3 text-sm text-muted-foreground">
      <span className="tabular-nums">
        {offset + 1}–{end} of {total}
      </span>
      {offset > 0 && (
        <Link className="hover:text-foreground hover:underline" href={href(Math.max(offset - limit, 0))}>
          Previous
        </Link>
      )}
      {end < total && (
        <Link className="hover:text-foreground hover:underline" href={href(end)}>
          Next
        </Link>
      )}
    </div>
  );
}
