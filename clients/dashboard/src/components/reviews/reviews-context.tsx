"use client";

import { HelpCircle, RefreshCw, Search } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { narrowSections, pullPath } from "@/lib/reviews/text";
import type { QueueData, QueueSection } from "@/lib/reviews/types";
import { GarmrrDog } from "./dog";
import { ReviewsApiError, useKeys, useLive, useToast } from "./hooks";
import "./reviews.css";

interface ReviewsContextValue {
  data: QueueData | null;
  error: ReviewsApiError | null;
  loading: boolean;
  refresh: () => Promise<void>;
  search: string;
  setSearch: (value: string) => void;
  repo: string;
  setRepo: (value: string) => void;
  sections: QueueSection[];
  order: string[];
  waiting: number;
  tell: (text: string, bad?: boolean) => void;
}

const ReviewsContext = createContext<ReviewsContextValue | null>(null);

export function useReviewsContext(): ReviewsContextValue {
  const ctx = useContext(ReviewsContext);
  if (!ctx) throw new Error("useReviewsContext must be used inside ReviewsProvider");
  return ctx;
}

const SHORTCUTS: ReadonlyArray<readonly [string, string]> = [
  ["j k", "Next and previous pull request"],
  ["enter", "Open the selected pull request"],
  ["/", "Search"],
  ["g", "Back to the queue"],
  ["o", "Overview"],
  ["f", "Files"],
  ["r a", "Approve"],
  ["r n", "Request changes"],
  ["r c", "Comment"],
  ["ctrl enter", "Send what you wrote"],
  ["?", "This list"],
];

function within<T>(list: T[], index: number): T | undefined {
  if (!list.length) return undefined;
  return list[Math.min(list.length - 1, Math.max(0, index))];
}

function parseCurrentPull(pathname: string) {
  const match = /^\/reviews\/([\w.-]+\/[\w.-]+)\/pull\/(\d+)(\/files)?\/?$/.exec(pathname);
  if (!match) return null;
  return {
    repo: match[1],
    number: Number(match[2]),
    tab: match[3] ? ("files" as const) : ("overview" as const),
  };
}

export function ReviewsProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { data, error, loading, refresh } = useLive<QueueData>("/api/reviews/queue");
  const [search, setSearch] = useState("");
  const [repo, setRepo] = useState("");
  const [helpOpen, setHelpOpen] = useState(false);
  const [toast, tell] = useToast();
  const lastVisited = useRef<string | null>(null);

  const here = useMemo(() => parseCurrentPull(pathname), [pathname]);
  useEffect(() => {
    if (here) lastVisited.current = pullPath(here);
  }, [here]);

  const sections = useMemo(
    () => narrowSections(data?.sections ?? [], search, repo),
    [data?.sections, search, repo],
  );

  const order = useMemo(
    () =>
      sections
        .filter((s) => s.id !== "merged")
        .flatMap((s) => s.pulls)
        .map((pr) => pullPath(pr)),
    [sections],
  );

  const waiting = data?.sections.find((s) => s.id === "review")?.pulls.length ?? 0;

  const step = useCallback(
    (by: number) => {
      if (here) {
        const next = within(order, order.indexOf(pullPath(here)) + by);
        if (next) router.push(next + (here.tab === "files" ? "/files" : ""));
        return;
      }
      const rows = [...document.querySelectorAll<HTMLAnchorElement>(".garmrr-root .gr-row")];
      const focused = rows.indexOf(document.activeElement as HTMLAnchorElement);
      const from =
        focused < 0
          ? rows.findIndex((row) => row.getAttribute("href") === lastVisited.current)
          : focused;
      within(rows, from < 0 ? 0 : from + by)?.focus();
    },
    [here, order, router],
  );

  const handleSearch = useCallback(
    (text: string) => {
      setSearch(text);
      if (here) router.push("/reviews");
    },
    [here, router],
  );

  useKeys({
    j: () => step(1),
    k: () => step(-1),
    g: () => router.push("/reviews"),
    "?": () => setHelpOpen(true),
    "/": () => {
      if (here) router.push("/reviews");
      setTimeout(() => document.getElementById("garmrr-search")?.focus(), 0);
    },
  });

  useEffect(() => {
    document.title = here
      ? `#${here.number} ${here.repo} | Somnia`
      : waiting
        ? `(${waiting}) PR Reviews | Somnia`
        : "PR Reviews | Somnia";
  }, [here, waiting]);

  const needsConnect =
    error?.code === "github-connect" ||
    error?.code === "github-setup" ||
    error?.status === 401;

  const value = useMemo<ReviewsContextValue>(
    () => ({
      data,
      error,
      loading,
      refresh,
      search,
      setSearch,
      repo,
      setRepo,
      sections,
      order,
      waiting,
      tell,
    }),
    [data, error, loading, refresh, search, repo, sections, order, waiting, tell],
  );

  return (
    <ReviewsContext.Provider value={value}>
      <div className="garmrr-root">
        <div className="gr-toolbar">
          <Link href="/reviews" className="gr-brand">
            <GarmrrDog pose="tile" size={26} />
            <span>PR Review Queue</span>
          </Link>
          {data?.sample && <span className="gr-sample">Sample data</span>}
          {!needsConnect && (
            <label className="gr-search">
              <Search size={14} aria-hidden="true" />
              <span className="sr-only">Search pull requests</span>
              <input
                id="garmrr-search"
                type="search"
                placeholder="Search title, author, branch"
                value={search}
                onChange={(e) => handleSearch(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") e.currentTarget.blur();
                }}
              />
              <kbd className="gr-kbd">/</kbd>
            </label>
          )}
          <div className="gr-tools">
            {data && (
              <span className="hidden text-xs text-muted-foreground sm:inline">
                @{data.viewer.login}
              </span>
            )}
            <button
              type="button"
              className="gr-round"
              title="Refresh pull requests"
              aria-label="Refresh pull requests"
              onClick={() => void refresh()}
            >
              <RefreshCw size={15} />
            </button>
            <button
              type="button"
              className="gr-round"
              title="Keyboard shortcuts (?)"
              aria-label="Keyboard shortcuts"
              onClick={() => setHelpOpen(true)}
            >
              <HelpCircle size={15} />
            </button>
          </div>
        </div>

        {children}

        <Dialog open={helpOpen} onOpenChange={setHelpOpen}>
          <DialogContent className="sm:max-w-md">
            <DialogHeader>
              <DialogTitle>Keyboard shortcuts</DialogTitle>
              <DialogDescription>Navigate and review pull requests without leaving the keyboard.</DialogDescription>
            </DialogHeader>
            <dl className="grid gap-2 text-sm">
              {SHORTCUTS.map(([keys, does]) => (
                <div key={keys} className="flex items-center justify-between py-1">
                  <dd className="text-muted-foreground">{does}</dd>
                  <dt className="flex gap-1">
                    {keys.split(" ").map((key) => (
                      <kbd
                        key={key}
                        className="rounded border bg-muted px-1.5 py-0.5 font-mono text-xs text-foreground"
                      >
                        {key}
                      </kbd>
                    ))}
                  </dt>
                </div>
              ))}
            </dl>
          </DialogContent>
        </Dialog>

        {toast && (
          <div className="gr-toasts" role={toast.bad ? "alert" : "status"}>
            <div key={toast.id} className={toast.bad ? "gr-toast bad" : "gr-toast"}>
              {toast.text}
            </div>
          </div>
        )}
      </div>
    </ReviewsContext.Provider>
  );
}
