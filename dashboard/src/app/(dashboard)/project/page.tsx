import Link from "next/link";

import { Pager, type SortState } from "@/components/data-table/sort-header";
import { LearningFilters, type LearningFilterValues } from "@/components/learnings/learning-filters";
import { LearningTable } from "@/components/learnings/learning-table";
import { ANY_FILTER } from "@/components/memory-filters";
import { LEARNING_SORTS, type LearningSort, PROFILE_SECTIONS, type ProfileSection, somnia, unwrap } from "@/lib/api/client";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 100;

type Search = Record<string, string | string[] | undefined>;

function first(value: string | string[] | undefined): string | undefined {
  const single = Array.isArray(value) ? value[0] : value;
  return single && single !== ANY_FILTER ? single : undefined;
}

function asSection(value: string | undefined): ProfileSection | undefined {
  return PROFILE_SECTIONS.find((s) => s.key === value)?.key;
}

function asSort(value: string | undefined): LearningSort {
  return LEARNING_SORTS.find((s) => s === value) ?? "updated_at";
}

export default async function ProjectPage({ searchParams }: { searchParams: Promise<Search> }) {
  const params = await searchParams;
  const sort = asSort(first(params.sort));
  const order = first(params.order) === "asc" ? "asc" : "desc";
  const offset = Math.max(Number(first(params.offset)) || 0, 0);
  const values: LearningFilterValues = {
    q: first(params.q),
    repo: first(params.repo),
    section: asSection(first(params.section)),
    include_retired: first(params.include_retired) === "true",
    sort,
    order,
  };
  const api = await somnia();
  const [repoRows, page] = await Promise.all([
    api.GET("/v1/repos").then(unwrap),
    api
      .GET("/v1/project-learnings", {
        params: {
          query: {
            q: values.q,
            repo: values.repo,
            section: asSection(values.section),
            include_retired: values.include_retired,
            limit: PAGE_SIZE,
            offset,
            sort,
            order,
          },
        },
      })
      .then(unwrap),
  ]);
  const repos = [...new Set(repoRows.map((r) => r.repo))];
  const current: Record<string, string> = {};
  for (const [key, value] of Object.entries(params)) {
    const single = first(value);
    if (single && key !== "offset") current[key] = single;
  }
  const state: SortState = { path: "/project", params: current, sort, order };

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold">Project learnings</h1>
        <p className="text-sm text-muted-foreground">
          What dreaming has learned per repo: stack, conventions, decisions, open work and pitfalls. Each learning links back
          to the memory or checkpoint it came from.
        </p>
      </div>
      <div className="flex flex-wrap gap-2 text-sm">
        {PROFILE_SECTIONS.map(({ key, title }) => {
          const next = new URLSearchParams(current);
          if (values.section === key) next.delete("section");
          else next.set("section", key);
          const query = next.toString();
          return (
            <Link
              key={key}
              href={query ? `/project?${query}` : "/project"}
              className={`rounded-md border px-2.5 py-1 ${values.section === key ? "border-ring bg-muted" : "hover:bg-muted"}`}
            >
              {title} <span className="tabular-nums text-muted-foreground">{page.sections[key] ?? 0}</span>
            </Link>
          );
        })}
      </div>
      <LearningFilters values={values} repos={repos} />
      <LearningTable items={page.items} sort={state} />
      <Pager state={state} offset={offset} limit={PAGE_SIZE} total={page.total} />
    </div>
  );
}
