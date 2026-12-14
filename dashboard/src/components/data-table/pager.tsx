"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { buttonVariants } from "@/components/ui/button";
import { PAGE_SIZES } from "@/lib/paging";

export interface PagerProps {
  path: string;
  /** Current query parameters, including page and size. */
  params: Record<string, string>;
  page: number;
  size: number;
  total: number;
  /** Prefix for the page and size parameters when a page has two pagers. */
  prefix?: string;
}

function href(props: PagerProps, changes: Record<string, string | null>): string {
  const next = new URLSearchParams(props.params);
  for (const [key, value] of Object.entries(changes)) {
    if (value === null) next.delete(key);
    else next.set(key, value);
  }
  const query = next.toString();
  return query ? props.path + "?" + query : props.path;
}

/** Previous/next buttons, an "x-y of N" label and a page-size selector. Always shown. */
export function Pager(props: PagerProps) {
  const router = useRouter();
  const prefix = props.prefix ?? "";
  const pageKey = prefix + "page";
  const sizeKey = prefix + "size";
  const { page, size, total } = props;
  const start = total === 0 ? 0 : (page - 1) * size + 1;
  const end = Math.min(page * size, total);
  const hasPrev = page > 1;
  const hasNext = end < total;
  const button = buttonVariants({ variant: "outline", size: "sm" });
  const disabled = "pointer-events-none opacity-50";

  return (
    <nav aria-label="Pagination" className="flex flex-wrap items-center justify-end gap-3 text-sm text-muted-foreground">
      <label className="flex items-center gap-2">
        Rows per page
        <select
          aria-label="Rows per page"
          className="h-8 rounded-md border bg-background px-2 text-foreground"
          value={size}
          onChange={(event) => router.push(href(props, { [sizeKey]: event.target.value, [pageKey]: null }))}
        >
          {PAGE_SIZES.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      </label>
      <span className="tabular-nums">
        {start}–{end} of {total}
      </span>
      {hasPrev ? (
        <Link className={button} href={href(props, { [pageKey]: page - 1 > 1 ? String(page - 1) : null })}>
          Prev
        </Link>
      ) : (
        <span aria-disabled="true" className={button + " " + disabled}>
          Prev
        </span>
      )}
      {hasNext ? (
        <Link className={button} href={href(props, { [pageKey]: String(page + 1) })}>
          Next
        </Link>
      ) : (
        <span aria-disabled="true" className={button + " " + disabled}>
          Next
        </span>
      )}
    </nav>
  );
}
