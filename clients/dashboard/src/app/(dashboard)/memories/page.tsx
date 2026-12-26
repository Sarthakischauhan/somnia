import { Pager } from "@/components/data-table/pager";
import { type SortState } from "@/components/data-table/sort-header";
import { MemoryTable } from "@/components/memories/memory-table";
import { QuickAddDialog } from "@/components/memories/quick-add-dialog";
import { ANY_FILTER, MemoryFilters, type MemoryFilterValues } from "@/components/memory-filters";
import {
  MEMORY_SCOPES,
  MEMORY_SORTS,
  MEMORY_TYPES,
  type MemoryScope,
  type MemorySort,
  type MemoryType,
  somnia,
  unwrap,
} from "@/lib/api/client";
import type { Memory, RepoBranch } from "@/lib/api/types";
import { matchesFlags, readFlags, slicePage } from "@/lib/memory-provenance";
import { redirect } from "next/navigation";

import { clampPage, keepParams, readPaging, type Search } from "@/lib/paging";

export const dynamic = "force-dynamic";

const SCAN_SIZE = 200;

function cleanFilter(value: string | undefined): string | undefined {
  return value && value !== ANY_FILTER ? value : undefined;
}

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

function asType(value: string | undefined): MemoryType | undefined {
  return MEMORY_TYPES.find((t) => t === value);
}

function asScope(value: string | undefined): MemoryScope | undefined {
  return MEMORY_SCOPES.find((s) => s === value);
}

function asSort(value: string | undefined): MemorySort {
  return MEMORY_SORTS.find((s) => s === value) ?? "updated_at";
}

export default async function MemoriesPage({ searchParams }: { searchParams: Promise<Search> }) {
  const params = await searchParams;
  const flags = readFlags(params);
  const values: MemoryFilterValues = {
    q: cleanFilter(first(params.q)),
    repo: cleanFilter(first(params.repo)),
    branch: cleanFilter(first(params.branch)),
    type: asType(cleanFilter(first(params.type))),
    scope: asScope(cleanFilter(first(params.scope))),
    include_superseded: first(params.include_superseded) === "true",
    include_archived: first(params.include_archived) === "true",
    pinned: flags.pinned,
    stale: flags.stale,
  };
  const sort = asSort(first(params.sort));
  const order: "asc" | "desc" = first(params.order) === "asc" ? "asc" : "desc";
  values.sort = sort;
  values.order = order;
  const paging = readPaging(params);
  const api = await somnia();
  const query = {
    q: values.q,
    repo: values.repo,
    branch: values.branch,
    type: asType(values.type),
    scope: asScope(values.scope),
    include_superseded: values.include_superseded,
    include_archived: values.include_archived,
    sort,
    order,
  };
  const filtered = flags.pinned || flags.stale;
  let items: Memory[];
  let total: number;
  let repos: RepoBranch[];
  if (filtered) {
    // The list API has no pinned or stale filter, so scan the matching rows and page them here.
    const all: Memory[] = [];
    let offset = 0;
    let overviewRepos: RepoBranch[] = [];
    for (;;) {
      const overview = unwrap(
        await api.GET("/v1/memories/overview", { params: { query: { ...query, limit: SCAN_SIZE, offset } } }),
      );
      overviewRepos = overview.repos;
      all.push(...overview.memories.items);
      offset += SCAN_SIZE;
      if (overview.memories.items.length < SCAN_SIZE || all.length >= overview.memories.total) break;
    }
    const matched = all.filter((memory) => matchesFlags(memory, flags));
    total = matched.length;
    items = slicePage(matched, paging.offset, paging.size);
    repos = overviewRepos;
  } else {
    const overview = unwrap(
      await api.GET("/v1/memories/overview", {
        params: { query: { ...query, limit: paging.size, offset: paging.offset } },
      }),
    );
    items = overview.memories.items;
    total = overview.memories.total;
    repos = overview.repos;
  }
  const current = keepParams(params, ["page"]);
  const state: SortState = { path: "/memories", params: current, sort, order };

  const shown = clampPage(paging, total);
  if (shown.page !== paging.page) {
    // Past the last page (rows archived, or a stale link): go to the last page, filters kept.
    const last = new URLSearchParams(keepParams(params, ["page"]));
    if (shown.page > 1) last.set("page", String(shown.page));
    redirect(last.size ? "/memories?" + last.toString() : "/memories");
  }
  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Memories</h1>
          <p className="text-sm text-muted-foreground">{total} matching memories</p>
        </div>
        <QuickAddDialog repos={[...new Set(repos.map((repo) => repo.repo))]} />
      </div>
      <MemoryFilters values={values} repos={repos} size={first(params.size)} />
      <MemoryTable key={shown.page + ":" + shown.size} items={items} sort={state} />
      <Pager path="/memories" params={keepParams(params)} page={shown.page} size={shown.size} total={total} />
    </div>
  );
}
