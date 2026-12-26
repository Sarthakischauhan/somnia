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
  next.delete("page");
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
