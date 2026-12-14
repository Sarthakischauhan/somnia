import { Pager, type SortState } from "@/components/data-table/sort-header";
import { MemoryTable } from "@/components/memories/memory-table";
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

export const dynamic = "force-dynamic";

const PAGE_SIZE = 100;

type Search = Record<string, string | string[] | undefined>;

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
  const offset = Math.max(Number(first(params.offset)) || 0, 0);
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
          limit: PAGE_SIZE,
          offset,
          sort,
          order,
        },
      },
    })
    .then(unwrap);
  const page = overview.memories;
  const current: Record<string, string> = {};
  for (const [key, value] of Object.entries(params)) {
    const single = first(value);
    if (single && key !== "offset") current[key] = single;
  }
  const state: SortState = { path: "/memories", params: current, sort, order };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Memories</h1>
        <p className="text-sm text-muted-foreground">{page.total} matching memories</p>
      </div>
      <MemoryFilters values={values} repos={overview.repos} />
      <MemoryTable items={page.items} sort={state} />
      <Pager state={state} offset={offset} limit={PAGE_SIZE} total={page.total} />
    </div>
  );
}
