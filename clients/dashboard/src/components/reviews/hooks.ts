"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { DraftComment, DraftReview, PullDetail, ReviewEvent } from "@/lib/reviews/types";

const POLL_MS = 30_000;
const KEY_CHORD_MS = 1500;
const TYPING_SELECTOR = "input:not([type=checkbox]), textarea, select, dialog, [role=dialog]";

export interface ApiErrorPayload {
  error?: string;
  code?: "unauthenticated" | "github-connect" | "github-setup";
  canConnectApp?: boolean;
  canReconnectSupabase?: boolean;
}

export class ReviewsApiError extends Error {
  status: number;
  code?: ApiErrorPayload["code"];
  canConnectApp: boolean;
  canReconnectSupabase: boolean;

  constructor(status: number, payload: ApiErrorPayload | null) {
    super(payload?.error ?? "The review queue did not answer");
    this.status = status;
    this.code = payload?.code;
    this.canConnectApp = Boolean(payload?.canConnectApp);
    this.canReconnectSupabase = Boolean(payload?.canReconnectSupabase);
  }
}

export async function reviewsApiCall<T>(url: string, body?: Record<string, unknown>): Promise<T> {
  let res: Response;
  try {
    res = await fetch(
      url,
      body
        ? {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }
        : undefined,
    );
  } catch {
    throw new ReviewsApiError(0, { error: "You seem to be offline" });
  }
  const answer = (await res.json().catch(() => null)) as (T & ApiErrorPayload) | null;
  if (!res.ok) throw new ReviewsApiError(res.status, answer);
  return answer as T;
}

export function useLive<T>(url: string, onData?: (data: T) => void) {
  const [state, setState] = useState<{
    url: string;
    data: T | null;
    error: ReviewsApiError | null;
    loading: boolean;
  }>({ url, data: null, error: null, loading: true });
  const newest = useRef(0);
  const onDataRef = useRef(onData);
  useEffect(() => {
    onDataRef.current = onData;
  });

  const load = useCallback(async () => {
    const turn = ++newest.current;
    try {
      const data = await reviewsApiCall<T>(url);
      if (turn === newest.current) {
        onDataRef.current?.(data);
        setState({ url, data, error: null, loading: false });
      }
    } catch (err) {
      const error = err instanceof ReviewsApiError ? err : new ReviewsApiError(0, { error: String(err) });
      if (turn === newest.current) {
        setState((old) => ({
          url,
          data: old.url === url ? old.data : null,
          error,
          loading: false,
        }));
      }
    }
  }, [url]);

  useEffect(() => {
    let cancelled = false;
    const run = async () => {
      if (cancelled) return;
      await load();
    };
    const initial = setTimeout(() => void run(), 0);
    const look = () => {
      if (document.visibilityState === "visible") void run();
    };
    const timer = setInterval(look, POLL_MS);
    document.addEventListener("visibilitychange", look);
    return () => {
      cancelled = true;
      newest.current += 1;
      clearTimeout(initial);
      clearInterval(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, [load]);

  const current = state.url === url;
  return {
    data: current ? state.data : null,
    error: current ? state.error : null,
    loading: current ? state.loading : true,
    refresh: load,
  };
}

export function useKeys(keys: Record<string, () => void>) {
  const current = useRef(keys);
  const last = useRef<{ key: string; at: number }>({ key: "", at: 0 });
  useEffect(() => {
    current.current = keys;
  });

  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented || target?.closest?.(TYPING_SELECTOR)) {
        return;
      }
      const both =
        Date.now() - last.current.at < KEY_CHORD_MS ? current.current[`${last.current.key} ${e.key}`] : undefined;
      const act = both ?? current.current[e.key];
      last.current = { key: e.key, at: Date.now() };
      if (!act) return;
      e.preventDefault();
      act();
    };
    window.addEventListener("keydown", down);
    return () => window.removeEventListener("keydown", down);
  }, []);
}

function readStored<T>(key: string): T | null {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function writeStored(key: string, value: unknown) {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, JSON.stringify(value));
  } catch {}
}

const EMPTY_DRAFT: DraftReview = { comments: [], body: "" };

export function useDraft(target: { repo: string; number: number }) {
  const key = `somnia-garmrr-draft:${target.repo.toLowerCase()}#${target.number}`;
  const [draft, setDraft] = useState<DraftReview>(() => ({
    ...EMPTY_DRAFT,
    ...(typeof window !== "undefined" ? readStored<Partial<DraftReview>>(key) : null),
  }));

  const change = useCallback(
    (edit: (old: DraftReview) => Partial<DraftReview>) => {
      setDraft((old) => {
        const next = { ...old, ...edit(old) };
        writeStored(key, next.comments.length || next.body ? next : null);
        return next;
      });
    },
    [key],
  );

  return {
    ...draft,
    write: useCallback((body: string) => change(() => ({ body })), [change]),
    add: useCallback(
      (comment: Omit<DraftComment, "id">) =>
        change(({ comments }) => ({ comments: [...comments, { ...comment, id: Date.now() }] })),
      [change],
    ),
    drop: useCallback(
      (...gone: DraftComment[]) =>
        change(({ comments }) => ({
          comments: comments.filter((c) => !gone.some((g) => g.id === c.id)),
        })),
      [change],
    ),
    clear: useCallback(() => change(() => EMPTY_DRAFT), [change]),
  };
}

export interface ToastMessage {
  id: number;
  text: string;
  bad: boolean;
}

export function useToast() {
  const [toast, setToast] = useState<ToastMessage | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const tell = useCallback((text: string, bad = false) => {
    if (timer.current) clearTimeout(timer.current);
    setToast({ id: Date.now(), text, bad });
    timer.current = setTimeout(() => setToast(null), bad ? 6000 : 3500);
  }, []);

  useEffect(() => {
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  return [toast, tell] as const;
}

export const REVIEW_EVENTS: Record<ReviewEvent, { name: string; done: string }> = {
  APPROVE: { name: "Approve", done: "Approved" },
  REQUEST_CHANGES: { name: "Request changes", done: "Changes requested" },
  COMMENT: { name: "Comment", done: "Comment sent" },
};

function mergeOpened(opened: PullDetail, now: PullDetail): PullDetail {
  if (opened.head === now.head) return now;
  const placed = new Map(opened.threads.map((t) => [t.id, t]));
  return {
    ...now,
    head: opened.head,
    diffs: opened.diffs,
    files: opened.files,
    additions: opened.additions,
    deletions: opened.deletions,
    newer: true,
    threads: now.threads.map((t) => {
      const prior = placed.get(t.id);
      if (prior) {
        return {
          ...t,
          line: prior.line,
          was: prior.was,
          start: prior.start,
          side: prior.side,
          outdated: prior.outdated,
        };
      }
      return { ...t, line: null, late: true };
    }),
  };
}

export function usePull(
  here: { repo: string; number: number },
  options: { tell: (text: string, bad?: boolean) => void; changed: () => void },
) {
  const [opened, setOpened] = useState<PullDetail | null>(null);
  const [viewed, setViewed] = useState<Record<string, boolean>>({});

  const { data, error, loading, refresh } = useLive<PullDetail>(
    `/api/reviews/pulls/${here.repo}/${here.number}`,
    (incoming) => {
      setOpened((prev) =>
        !prev || prev.repo !== incoming.repo || prev.number !== incoming.number || prev.head === incoming.head
          ? incoming
          : prev,
      );
    },
  );

  const effectiveOpened =
    data && (!opened || opened.repo !== data.repo || opened.number !== data.number || opened.head === data.head)
      ? data
      : opened;

  const seen = data && effectiveOpened ? mergeOpened(effectiveOpened, data) : null;
  const pr: PullDetail | null = seen
    ? { ...seen, diffs: seen.diffs.map((file) => ({ ...file, viewed: viewed[file.path] ?? file.viewed })) }
    : null;

  const mark = useCallback((path: string, isViewed: boolean) => {
    setViewed((old) => ({ ...old, [path]: isViewed }));
  }, []);

  const catchUp = useCallback(() => {
    if (data) setOpened(data);
    setViewed({});
  }, [data]);

  const send = useCallback(
    async (action: string, body: Record<string, unknown>, done?: string | false) => {
      try {
        await reviewsApiCall(`/api/reviews/pulls/${here.repo}/${here.number}/${action}`, body);
        if (done) options.tell(done);
        options.changed();
        return true;
      } catch (err) {
        options.tell(err instanceof Error ? err.message : "Action failed", true);
        return false;
      } finally {
        void refresh();
      }
    },
    [here.repo, here.number, options, refresh],
  );

  const act = {
    catchUp,
    ask: () => send("comments", { body: "/garmrr" }, "Asked garmrr for another review"),
    comment: (body: string) => send("comments", { body }, "Comment sent"),
    merge: (head: string) =>
      pr ? send("merge", { head, method: pr.merge.method }, `Merged #${here.number}`) : Promise.resolve(false),
    reply: (thread: { comments: Array<{ id: number }> }, body: string) =>
      send("replies", { comment: thread.comments[0]?.id, body }, "Reply sent"),
    resolve: (thread: { id: string; resolved: boolean }) =>
      send("threads", { id: thread.id, resolved: !thread.resolved }, thread.resolved ? "Open again" : "Resolved"),
    say: (comment: Omit<DraftComment, "id">) =>
      send("reviews", { event: "COMMENT", head: comment.head, comments: [comment] }, "Comment sent"),
    review: async (
      event: ReviewEvent,
      draft: { body: string; comments: DraftComment[]; drop: (...gone: DraftComment[]) => void },
    ) => {
      if (!pr) return false;
      const { head } = pr;
      const done = `${REVIEW_EVENTS[event].done} on #${here.number}`;
      const olderMap = new Map<string, DraftComment[]>();
      const rest: DraftComment[] = [];
      for (const c of draft.comments) {
        if (c.head === head) rest.push(c);
        else olderMap.set(c.head, [...(olderMap.get(c.head) ?? []), c]);
      }
      const batches: Array<[string, DraftComment[]] | null> = [...olderMap.entries()];
      if (event !== "COMMENT" || draft.body.trim() || rest.length) batches.push(null);
      for (const [index, batch] of batches.entries()) {
        const last = index === batches.length - 1 ? done : false;
        const ok = await send(
          "reviews",
          batch
            ? { event: "COMMENT", head: batch[0], comments: batch[1] }
            : { event, body: draft.body, head, comments: rest },
          last,
        );
        if (!ok) return false;
        draft.drop(...(batch ? batch[1] : rest));
      }
      return true;
    },
    view: async (file: { path: string }, isViewed: boolean) => {
      if (!pr) return;
      mark(file.path, isViewed);
      if (!(await send("viewed", { id: pr.id, path: file.path, viewed: isViewed }))) {
        mark(file.path, !isViewed);
      }
    },
  };

  return { pr, error, loading, refresh, act };
}
