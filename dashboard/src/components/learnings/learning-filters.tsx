"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { FilterSelect } from "@/components/memory-filters";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PROFILE_SECTIONS } from "@/lib/api/types";

export interface LearningFilterValues {
  q?: string;
  repo?: string;
  section?: string;
  include_retired?: boolean;
  sort?: string;
  order?: string;
}

export function LearningFilters({ values, repos, size }: { values: LearningFilterValues; repos: string[]; size?: string }) {
  const router = useRouter();
  const [query, setQuery] = useState(values.q ?? "");
  const debounce = useRef<number | undefined>(undefined);

  function apply(next: LearningFilterValues) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(next)) {
      if (typeof value === "string" && value) params.set(key, value);
      if (value === true) params.set(key, "true");
    }
    // Keep the page size; a filter change drops page, so it starts again at page 1.
    if (size) params.set("size", size);
    const queryString = params.toString();
    router.replace(queryString ? `/project?${queryString}` : "/project");
  }

  useEffect(() => () => window.clearTimeout(debounce.current), []);

  function scheduleSearch(nextQuery: string) {
    setQuery(nextQuery);
    window.clearTimeout(debounce.current);
    debounce.current = window.setTimeout(() => {
      const trimmed = nextQuery.trim();
      if ((values.q ?? "") !== trimmed) apply({ ...values, q: trimmed || undefined });
    }, 300);
  }

  return (
    <div className="flex flex-wrap items-end gap-3">
      <div className="grid gap-1.5">
        <Label htmlFor="learning-search">Search</Label>
        <Input id="learning-search" value={query} placeholder="Search learnings" className="w-64" onChange={(event) => scheduleSearch(event.target.value)} />
      </div>
      <FilterSelect label="Repo" value={values.repo} options={repos} onChange={(repo) => apply({ ...values, repo })} />
      <FilterSelect label="Section" value={values.section} options={PROFILE_SECTIONS.map((s) => s.key)} onChange={(section) => apply({ ...values, section })} />
      <label className="flex h-8 items-center gap-2 text-sm">
        <input type="checkbox" checked={values.include_retired ?? false} onChange={(event) => apply({ ...values, include_retired: event.target.checked })} />
        Retired
      </label>
    </div>
  );
}
