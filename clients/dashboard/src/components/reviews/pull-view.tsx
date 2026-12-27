"use client";

import { ArrowLeft, ArrowRight, Check, Circle, ExternalLink, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useEffect, useRef, useState } from "react";

import { ago, count, pullPath } from "@/lib/reviews/text";
import type {
  DraftComment,
  Gate,
  MergeMethod,
  PullDetail,
  QueueSection,
  ReviewEvent,
  ReviewThread,
} from "@/lib/reviews/types";
import { GarmrrDog } from "./dog";
import { FilesView } from "./files-view";
import { REVIEW_EVENTS, useDraft, useKeys, usePull } from "./hooks";
import {
  AlertBox,
  Avatar,
  Byline,
  CheckList,
  Chip,
  FailedBox,
  Field,
  Prose,
  QuietPage,
  ReviewerBadge,
  Size,
  Writer,
  isPullBusy,
  unsettledCount,
} from "./primitives";
import { useReviewsContext } from "./reviews-context";
import { threadAnchor } from "./thread-card";

const MERGE_METHODS: Record<MergeMethod, string> = {
  MERGE: "Merge",
  SQUASH: "Squash and merge",
  REBASE: "Rebase and merge",
};

const REVIEWED_LABELS: Record<string, string> = {
  APPROVED: "approved ",
  CHANGES_REQUESTED: "asked for changes ",
  DISMISSED: "had a review withdrawn ",
  COMMENTED: "commented ",
};

function QueueRail({
  sections,
  here,
}: {
  sections: QueueSection[];
  here: { repo: string; number: number };
}) {
  const activePath = pullPath(here);
  return (
    <nav className="gr-rail" aria-label="Queue">
      {sections
        .filter((s) => s.pulls.length > 0 && s.id !== "merged")
        .map((section) => (
          <div key={section.id}>
            <h2>
              <span>{section.title}</span>
              <small>{section.pulls.length}</small>
            </h2>
            {section.pulls.map((pr) => {
              const href = pullPath(pr);
              const on = href === activePath;
              return (
                <Link
                  key={href}
                  href={href}
                  className={on ? "on" : undefined}
                  aria-current={on ? "page" : undefined}
                >
                  <b>{pr.title}</b>
                  <small>
                    {pr.repo.split("/")[1]} #{pr.number}
                  </small>
                </Link>
              );
            })}
          </div>
        ))}
    </nav>
  );
}

function GateItem({ gate }: { gate: Gate }) {
  const look = gate.ok === true ? "good" : gate.ok === false ? "bad" : "open";
  return (
    <li className={`gr-gate ${look}`}>
      {gate.ok === true ? (
        <Check size={15} strokeWidth={2.2} aria-hidden="true" />
      ) : gate.ok === false ? (
        <X size={15} strokeWidth={2.2} aria-hidden="true" />
      ) : (
        <Circle size={14} strokeWidth={2} aria-hidden="true" />
      )}
      <b>{gate.name}</b>
      <span>{gate.detail}</span>
    </li>
  );
}

function MergeControl({
  pr,
  wrong,
  merge,
}: {
  pr: PullDetail;
  wrong: Gate[];
  merge: (head: string) => Promise<boolean>;
}) {
  const [confirmSha, setConfirmSha] = useState<string | null>(null);
  const { method } = pr.merge;
  const blocked = pr.newer ? "Look at the new commits first" : pr.merge.blocked;
  const unsettled = wrong.length
    ? `, with ${wrong.map((g) => g.name.toLowerCase()).join(" and ")} unsettled`
    : "";

  const runMerge = async () => {
    if (!confirmSha) return;
    await merge(confirmSha);
    setConfirmSha(null);
  };

  if (confirmSha === pr.head && !blocked) {
    return (
      <div className="gr-merge-row">
        <p>
          {MERGE_METHODS[method]} #{pr.number} into <code>{pr.base}</code>
          {unsettled}?
        </p>
        <button type="button" className="gr-btn quiet" onClick={() => setConfirmSha(null)}>
          Cancel
        </button>
        <button type="button" className="gr-btn main" onClick={() => void runMerge()}>
          Yes, merge
        </button>
      </div>
    );
  }

  return (
    <div className="gr-merge-row">
      <p>{blocked ?? `Merges into ${pr.base} under your name.`}</p>
      <button
        type="button"
        className={!wrong.length ? "gr-btn main" : "gr-btn"}
        disabled={Boolean(blocked)}
        onClick={() => setConfirmSha(pr.head)}
      >
        {MERGE_METHODS[method]}
      </button>
    </div>
  );
}

function statusHeadline(pr: PullDetail, wrong: Gate[]): string {
  if (pr.draft) return "Still a draft";
  if (wrong.length) return `${count(wrong.length, "thing")} to settle before the merge`;
  return pr.merge.blocked || pr.newer ? "Not ready to merge" : "Nothing stands in the way";
}

function StatusSection({
  pr,
  ask,
  merge,
}: {
  pr: PullDetail;
  ask: () => Promise<boolean>;
  merge: (head: string) => Promise<boolean>;
}) {
  const wrong = pr.gates.filter((g) => g.ok === false);
  if (pr.state !== "OPEN") {
    return (
      <section className="gr-status">
        <h2>{pr.state === "MERGED" ? "Merged" : "Closed"}</h2>
      </section>
    );
  }
  return (
    <section className="gr-status">
      <div className="gr-title-row">
        <h2>{statusHeadline(pr, wrong)}</h2>
        {!pr.draft && !isPullBusy(pr) && (
          <button type="button" className="gr-btn" onClick={() => void ask()}>
            Ask garmrr again
          </button>
        )}
      </div>
      <ul>
        {pr.gates.map((gate) => (
          <GateItem key={gate.id} gate={gate} />
        ))}
      </ul>
      {!pr.draft && <MergeControl pr={pr} wrong={wrong} merge={merge} />}
    </section>
  );
}

function FoundSection({
  pr,
  onJump,
}: {
  pr: PullDetail;
  onJump: (thread: ReviewThread) => void;
}) {
  const all = pr.threads.filter((t) => t.finding);
  const open = all.filter((t) => !t.resolved);
  const closed = all.length - open.length;
  if (!pr.about && !open.length) return null;

  return (
    <section className="gr-found">
      <h2>
        <GarmrrDog pose="tile" size={22} />
        <span>What garmrr found</span>
        {pr.overview && (
          <a href={pr.overview} target="_blank" rel="noopener noreferrer">
            Full review
            <ExternalLink size={13} aria-hidden="true" />
          </a>
        )}
      </h2>
      {pr.garmrr.state === "outdated" && <AlertBox>This is about an older commit.</AlertBox>}
      {pr.about && (
        <p className="gr-about">
          {pr.about.split(/`([^`]+)`/).map((part, idx) =>
            idx % 2 ? <code key={idx}>{part}</code> : <Fragment key={idx}>{part}</Fragment>,
          )}
        </p>
      )}
      {open.length > 0 && (
        <ul className="gr-findings">
          {open.map((thread) => (
            <li key={thread.id}>
              <button type="button" onClick={() => onJump(thread)}>
                {thread.finding?.severity && (
                  <Chip kind={thread.finding.severity}>{thread.finding.severity}</Chip>
                )}
                <b>{thread.finding?.title}</b>
                <code>
                  {thread.path.split("/").at(-1)}
                  {thread.line ? `:${thread.line}` : ""}
                </code>
              </button>
            </li>
          ))}
        </ul>
      )}
      {closed > 0 && <p className="gr-fine">{count(closed, "finding")} already closed.</p>}
    </section>
  );
}

function ReviewDialog({
  pr,
  draft,
  event,
  setEvent,
  onSubmit,
  close,
}: {
  pr: PullDetail;
  draft: {
    body: string;
    comments: DraftComment[];
    write: (body: string) => void;
    drop: (...gone: DraftComment[]) => void;
    clear: () => void;
  };
  event: ReviewEvent;
  setEvent: (event: ReviewEvent) => void;
  onSubmit: (
    event: ReviewEvent,
    draft: { body: string; comments: DraftComment[]; drop: (...gone: DraftComment[]) => void },
  ) => Promise<boolean>;
  close: () => void;
}) {
  const [sending, setSending] = useState(false);
  const open = unsettledCount(pr);
  const kept = draft.comments.length;
  const needed = event === "REQUEST_CHANGES" || (event === "COMMENT" && !kept);
  const unread = Boolean(pr.newer && event === "APPROVE");
  const ready = !unread && (!needed || draft.body.trim() !== "");

  const send = async () => {
    if (!ready || sending) return;
    setSending(true);
    const ok = await onSubmit(event, draft);
    if (!ok) {
      setSending(false);
      return;
    }
    draft.clear();
    close();
  };

  return (
    <div
      className="gr-review-pop"
      role="dialog"
      aria-label="Your review"
      onKeyDown={(e) => {
        if (e.key === "Escape") close();
      }}
    >
      <h2>Your review</h2>
      <fieldset>
        {(Object.entries(REVIEW_EVENTS) as Array<[ReviewEvent, { name: string }]>).map(([id, { name }]) => (
          <label key={id} className={event === id ? "on" : undefined}>
            <input
              type="radio"
              name="event"
              checked={event === id}
              disabled={pr.mine && id !== "COMMENT"}
              onChange={() => setEvent(id)}
            />
            {name}
          </label>
        ))}
      </fieldset>
      {pr.mine && <p className="gr-fine">GitHub lets nobody approve their own pull request.</p>}
      <Field
        label="Summary"
        hint={needed ? "What should change? (needed)" : "Summary (optional)"}
        rows={4}
        value={draft.body}
        change={draft.write}
        send={() => void send()}
        focus
      />
      {kept > 0 && <p className="gr-fine">Sends {count(kept, "line comment")} with it.</p>}
      {unread && <AlertBox>New commits arrived. Look at them before you approve.</AlertBox>}
      {event === "APPROVE" && open > 0 && (
        <AlertBox>
          {count(open, "finding")} from garmrr {open === 1 ? "is" : "are"} still open.
        </AlertBox>
      )}
      <div className="gr-acts">
        <button type="button" className="gr-btn quiet" onClick={close}>
          Cancel
        </button>
        <button
          type="button"
          className="gr-btn main"
          disabled={!ready || sending}
          onClick={() => void send()}
        >
          {sending ? "Sending" : REVIEW_EVENTS[event].name}
        </button>
      </div>
    </div>
  );
}

export function PullView({
  repo,
  number,
  tab,
}: {
  repo: string;
  number: number;
  tab: "overview" | "files";
}) {
  const router = useRouter();
  const queue = useReviewsContext();
  const here = { repo, number };
  const { pr, error, loading, refresh, act } = usePull(here, {
    tell: queue.tell,
    changed: () => void queue.refresh(),
  });
  const draft = useDraft(here);
  const [reviewing, setReviewing] = useState(false);
  const [event, setEvent] = useState<ReviewEvent>("APPROVE");
  const [tree, setTree] = useState(true);
  const jumpTargetRef = useRef<string | null>(null);

  const filesTab = tab === "files";
  const kept = draft.comments.length;

  useEffect(() => {
    const target = jumpTargetRef.current;
    if (!target || !filesTab || !pr) return;
    const node = document.getElementById(threadAnchor(target));
    if (!node) return;
    node.scrollIntoView({ block: "center" });
    node.focus({ preventScroll: true });
    jumpTargetRef.current = null;
  }, [filesTab, pr]);

  const showTab = (nextTab: "overview" | "files") => {
    router.replace(pullPath(here, nextTab));
  };

  const startReview = (kind: ReviewEvent) => {
    if (pr?.state !== "OPEN") return;
    setEvent(pr.mine ? "COMMENT" : kind);
    setReviewing(true);
  };

  useKeys({
    o: () => showTab("overview"),
    f: () => (filesTab ? setTree((prev) => !prev) : showTab("files")),
    "r a": () => startReview("APPROVE"),
    "r n": () => startReview("REQUEST_CHANGES"),
    "r c": () => startReview("COMMENT"),
  });

  if (!pr) {
    if (error) return <FailedBox error={error} retry={() => void refresh()} />;
    return <QuietPage>{loading ? `Fetching #${number}…` : `Pull request #${number} not found.`}</QuietPage>;
  }

  const nextUrl = queue.order[queue.order.indexOf(pullPath(here)) + 1];

  return (
    <div className="gr-pull">
      <QueueRail sections={queue.sections} here={here} />
      <main className="min-w-0 pb-16">
        <header className="gr-heading">
          <Link className="gr-back" href="/reviews">
            <ArrowLeft size={14} aria-hidden="true" />
            Queue
          </Link>
          <h1>
            {pr.title} <span>#{pr.number}</span>
          </h1>
          <p>
            <Avatar who={pr.author} size={20} />
            <b>{pr.author.login}</b>
            <span>{pr.repo}</span>
            <span>
              <code>{pr.branch}</code> into <code>{pr.base}</code>
            </span>
            <Size of={pr} />
            <a href={pr.url} target="_blank" rel="noopener noreferrer">
              GitHub
              <ExternalLink size={13} aria-hidden="true" />
            </a>
          </p>
        </header>

        {error && (
          <div className="mt-3">
            <AlertBox role="alert">
              {error.message}. This is what it looked like before.
            </AlertBox>
          </div>
        )}

        <div className="gr-bar">
          <div className="gr-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={!filesTab}
              onClick={() => showTab("overview")}
            >
              Overview
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={filesTab}
              onClick={() => showTab("files")}
            >
              Files
              <small>{pr.files}</small>
            </button>
          </div>

          <div className="gr-acts">
            {nextUrl && (
              <Link
                className="gr-btn quiet"
                href={nextUrl + (filesTab ? "/files" : "")}
              >
                Next
                <ArrowRight size={14} aria-hidden="true" />
              </Link>
            )}
            {pr.state === "OPEN" && (
              <button
                type="button"
                className="gr-btn main"
                aria-expanded={reviewing}
                onClick={() =>
                  reviewing ? setReviewing(false) : startReview(kept ? "COMMENT" : "APPROVE")
                }
              >
                Review
                {kept > 0 && <small>{kept}</small>}
              </button>
            )}
          </div>

          {reviewing && (
            <ReviewDialog
              pr={pr}
              draft={draft}
              event={event}
              setEvent={setEvent}
              onSubmit={act.review}
              close={() => setReviewing(false)}
            />
          )}
        </div>

        {filesTab ? (
          <FilesView pr={pr} draft={draft} act={act} tree={tree} />
        ) : (
          <div className="gr-overview">
            <div>
              <StatusSection pr={pr} ask={act.ask} merge={act.merge} />
              <FoundSection
                pr={pr}
                onJump={(thread) => {
                  jumpTargetRef.current = thread.id;
                  showTab("files");
                }}
              />
              <section>
                <h2>Description</h2>
                {pr.body ? <Prose html={pr.body} /> : <p className="gr-fine">No description.</p>}
              </section>
              <section className="gr-conversation">
                <h2>Conversation</h2>
                {pr.talk.map((item) => (
                  <article key={item.id}>
                    <Byline who={item.author}>
                      {item.review ? REVIEWED_LABELS[item.review] ?? "" : ""}
                      {ago(item.at)}
                    </Byline>
                    {item.html && <Prose html={item.html} />}
                  </article>
                ))}
                <Writer
                  label="Comment on this pull request"
                  actions={[{ name: "Comment", act: act.comment }]}
                />
              </section>
            </div>
            <aside className="gr-beside">
              <h2>Reviewers</h2>
              {pr.reviewers.length ? (
                <ul>
                  {pr.reviewers.map((who) => (
                    <li key={who.login}>
                      <ReviewerBadge who={who} named />
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="gr-fine">Nobody was asked.</p>
              )}
              <h2>Checks</h2>
              {pr.checkList.length ? (
                <CheckList checks={pr.checkList} />
              ) : (
                <p className="gr-fine">None on this commit.</p>
              )}
            </aside>
          </div>
        )}

        {pr.newer && (
          <div className="gr-newer" role="status">
            <p>
              <b>New commits arrived.</b> You still see the version you opened.
            </p>
            <button
              type="button"
              className="gr-btn main"
              onClick={() => {
                act.catchUp();
                showTab("files");
                window.scrollTo(0, 0);
              }}
            >
              Show them
            </button>
          </div>
        )}
      </main>
    </div>
  );
}
