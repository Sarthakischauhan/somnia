/** URL-driven paging shared by the dashboard lists: ?page=N (1-based) and ?size=10|25|50|100. */

export type Search = Record<string, string | string[] | undefined>;

export const PAGE_SIZES = [10, 25, 50, 100] as const;
export const DEFAULT_PAGE_SIZE = 25;
/** The API refuses offsets past int4 (422); pages are clamped so the offset never exceeds it. */
export const MAX_OFFSET = 2 ** 31 - 1;

export interface Paging {
  page: number;
  size: number;
  offset: number;
}

export function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export function readPaging(params: Search, prefix = ""): Paging {
  const sizeParam = Number(first(params[prefix + "size"]));
  const size = PAGE_SIZES.find((s) => s === sizeParam) ?? DEFAULT_PAGE_SIZE;
  const lastPage = Math.floor(MAX_OFFSET / size) + 1;
  const page = Math.min(Math.max(Math.floor(Number(first(params[prefix + "page"]))) || 1, 1), lastPage);
  return { page, size, offset: (page - 1) * size };
}

/** The page to show: the requested one, or the last page when it is past the end. */
export function clampPage(paging: Paging, total: number): Paging {
  const last = Math.max(Math.ceil(total / paging.size), 1);
  if (paging.page <= last) return paging;
  return { ...paging, page: last, offset: (last - 1) * paging.size };
}

/** The current query string parameters except paging ones, for links that keep filters and sort. */
export function keepParams(params: Search, drop: string[] = []): Record<string, string> {
  const kept: Record<string, string> = {};
  for (const [key, value] of Object.entries(params)) {
    const single = first(value);
    if (single && !drop.includes(key)) kept[key] = single;
  }
  return kept;
}
