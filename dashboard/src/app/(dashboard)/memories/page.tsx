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
import { redirect } from "next/navigation";

import { clampPage, keepParams, readPaging, type Search } from "@/lib/paging";

export const dynamic = "force-dynamic";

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
  const values: MemoryFilterValues = {
    q: cleanFilter(first(params.q)),
    repo: cleanFilter(first(params.repo)),
    branch: cleanFilter(first(params.branch)),
    type: asType(cleanFilter(first(params.type))),
    scope: asScope(cleanFilter(first(params.scope))),
    include_superseded: first(params.include_superseded) === "true",
    include_archived: first(params.include_archived) === "true",
  };
  const sort = asSort(first(params.sort));
  const order = first(params.order) === "asc" ? "asc" : "desc";
  values.sort = sort;
  values.order = order;
  const paging = readPaging(params);
  const api = await somnia();
  const overview = await api
    .GET("/v1/memories/overview", {
      params: {
        query: {
          q: values.q,
          repo: values.repo,
          branch: values.branch,
          type: asType(values.type),
          scope: asScope(values.scope),
          include_superseded: values.include_superseded,
          include_archived: values.include_archived,
          limit: paging.size,
          offset: paging.offset,
          sort,
          order,
        },
      },
    })
    .then(unwrap);
  const page = overview.memories;
  const current = keepParams(params, ["page"]);
  const state: SortState = { path: "/memories", params: current, sort, order };

  const shown = clampPage(paging, page.total);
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
          <p className="text-sm text-muted-foreground">{page.total} matching memories</p>
        </div>
        <QuickAddDialog repos={[...new Set(overview.repos.map((repo) => repo.repo))]} />
      </div>
      <MemoryFilters values={values} repos={overview.repos} size={first(params.size)} />
      <MemoryTable key={shown.page + ":" + shown.size} items={page.items} sort={state} />
      <Pager path="/memories" params={keepParams(params)} page={shown.page} size={shown.size} total={page.total} />
    </div>
  );
}
