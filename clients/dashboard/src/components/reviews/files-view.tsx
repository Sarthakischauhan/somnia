"use client";

import { Check, Plus } from "lucide-react";
import { Fragment, useMemo, useState } from "react";

import { highlightLine } from "@/lib/reviews/colors";
import { type DiffRow, parsePatchRows } from "@/lib/reviews/patch";
import type { DiffFile, DraftComment, PullDetail, ReviewThread } from "@/lib/reviews/types";
import { AlertBox, Fold, Size, Writer } from "./primitives";
import { type ThreadActions, ThreadCard, UnsentCard } from "./thread-card";

const LONG_DIFF = 600;
const SIGNS: Record<string, string | undefined> = { added: "+", removed: "−" };

function fileAnchor(path: string): string {
  return `file-${path}`;
}

function folderOf(path: string): string {
  return path.slice(0, Math.max(0, path.lastIndexOf("/")));
}

function spotKey(item: { side: "LEFT" | "RIGHT"; line: number | null }): string {
  return `${item.side}${item.line ?? ""}`;
}

interface LineSelection {
  side: "LEFT" | "RIGHT";
  line: number;
  start?: number;
}

function fromLine(sel: LineSelection): number {
  return sel.start ?? sel.line;
}

function useLineRange() {
  const [range, setRange] = useState<LineSelection | null>(null);

  const pick = (row: Extract<DiffRow, { side: "LEFT" | "RIGHT" }>, further: boolean) => {
    setRange((old) => {
      const same = old?.side === row.side;
      if (further && same && old && row.line > fromLine(old)) {
        return { side: row.side, line: row.line, start: fromLine(old) };
      }
      return same && old?.line === row.line ? null : { side: row.side, line: row.line };
    });
  };

  const covers = (row: Extract<DiffRow, { side: "LEFT" | "RIGHT" }>) =>
    Boolean(range && range.side === row.side && row.line >= fromLine(range) && row.line <= range.line);

  return { range, pick, covers, clear: () => setRange(null) };
}

function FileTree({ files, threads }: { files: DiffFile[]; threads: ReviewThread[] }) {
  const folders = useMemo(() => {
    const map = new Map<string, DiffFile[]>();
    for (const file of files) {
      const folder = folderOf(file.path);
      map.set(folder, [...(map.get(folder) ?? []), file]);
    }
    return [...map.entries()];
  }, [files]);

  const openCount = (file: DiffFile) =>
    threads.filter((t) => t.path === file.path && !t.resolved).length;

  return (
    <nav className="gr-tree" aria-label="Changed files">
      {folders.map(([folder, inside]) => (
        <div key={folder || "__root__"}>
          {folder && <h4 title={folder}>{folder}</h4>}
          {inside.map((file) => {
            const open = openCount(file);
            return (
              <button
                key={file.path}
                type="button"
                className={file.viewed ? "seen" : undefined}
                title={file.path}
                onClick={() => document.getElementById(fileAnchor(file.path))?.scrollIntoView()}
              >
                <span>{file.path.split("/").at(-1)}</span>
                {open > 0 && <b>{open}</b>}
                {file.viewed && <Check size={12} aria-hidden="true" />}
              </button>
            );
          })}
        </div>
      ))}
    </nav>
  );
}

interface FilesActions extends ThreadActions {
  say: (comment: Omit<DraftComment, "id">) => Promise<boolean>;
  view: (file: { path: string }, viewed: boolean) => Promise<void>;
}

interface DraftHandle {
  comments: DraftComment[];
  add: (comment: Omit<DraftComment, "id">) => void;
  drop: (...gone: DraftComment[]) => void;
}

function FileDiff({
  file,
  head,
  threads,
  drafts,
  draft,
  act,
}: {
  file: DiffFile;
  head: string;
  threads: ReviewThread[];
  drafts: DraftComment[];
  draft: DraftHandle;
  act: FilesActions;
}) {
  const { range, pick, covers, clear } = useLineRange();
  const [showAll, setShowAll] = useState(false);
  const lines = useMemo(() => parsePatchRows(file.patch ?? ""), [file.patch]);
  const shown = showAll ? lines : lines.slice(0, LONG_DIFF);

  const insideSpots = useMemo(() => {
    const set = new Set<string>();
    for (const row of shown) {
      if (row.kind !== "hunk") set.add(spotKey(row));
    }
    return set;
  }, [shown]);

  const placed = threads.filter((t) => t.line && !t.outdated && insideSpots.has(spotKey(t)));
  const placedSet = new Set(placed);
  const loose = threads.filter((t) => !placedSet.has(t));

  const buildComment = (body: string): Omit<DraftComment, "id"> => ({
    head,
    path: file.path,
    line: range!.line,
    side: range!.side,
    ...(range?.start ? { start: range.start } : {}),
    body,
  });

  const addLater = (text: string) => {
    draft.add(buildComment(text));
    clear();
    return true;
  };

  const sendNow = async (text: string) => {
    const sent = await act.say(buildComment(text));
    if (sent) clear();
    return sent;
  };

  return (
    <>
      {loose.map((thread) => (
        <ThreadCard key={thread.id} thread={thread} act={act} />
      ))}
      <table className="gr-diff">
        <colgroup>
          <col className="n" />
          <col className="n" />
          <col className="gr-diff-add" />
          <col />
        </colgroup>
        <tbody>
          {shown.map((row, index) => {
            if (row.kind === "hunk") {
              return (
                <tr key={index} className="hunk">
                  <td className="n" />
                  <td className="n" />
                  <td />
                  <td>{row.text || `Line ${row.line}`}</td>
                </tr>
              );
            }
            const key = spotKey(row);
            const rowThreads = placed.filter((t) => spotKey(t) === key);
            const rowDrafts = drafts.filter((c) => spotKey(c) === key);
            const hasWriter = Boolean(range && spotKey(range) === key);
            const tokens = highlightLine(row.text, file.path);

            return (
              <Fragment key={index}>
                <tr className={`${row.kind}${covers(row) ? " chosen" : ""}`}>
                  <td className="n">{row.before ?? ""}</td>
                  <td className="n">{row.after ?? ""}</td>
                  <td className="gr-diff-add">
                    <button
                      type="button"
                      onClick={(e) => pick(row, e.shiftKey)}
                      aria-label={`Comment on line ${row.line}`}
                      title="Click to comment, Shift+click to select a range"
                    >
                      <Plus size={12} strokeWidth={2.4} aria-hidden="true" />
                    </button>
                  </td>
                  <td className="code">
                    <span className="sign" aria-hidden="true">
                      {SIGNS[row.kind] ?? ""}
                    </span>
                    <span>
                      {tokens.map(([kind, text], tokIdx) =>
                        kind ? (
                          <span key={tokIdx} className={kind}>
                            {text}
                          </span>
                        ) : (
                          <Fragment key={tokIdx}>{text}</Fragment>
                        ),
                      )}
                    </span>
                  </td>
                </tr>
                {rowThreads.map((thread) => (
                  <tr key={`t-${thread.id}`} className="between">
                    <td colSpan={4}>
                      <ThreadCard thread={thread} act={act} />
                    </td>
                  </tr>
                ))}
                {rowDrafts.map((comment) => (
                  <tr key={`d-${comment.id}`} className="between">
                    <td colSpan={4}>
                      <UnsentCard comment={comment} drop={draft.drop} />
                    </td>
                  </tr>
                ))}
                {hasWriter && range && (
                  <tr key="writer" className="between">
                    <td colSpan={4}>
                      <Writer
                        label={
                          range.start
                            ? `Comment on lines ${range.start} to ${range.line}`
                            : `Comment on line ${range.line}`
                        }
                        cancel={clear}
                        actions={[
                          { name: "Add to review", act: addLater },
                          { name: "Comment now", act: sendNow },
                        ]}
                      />
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
      {lines.length > shown.length && (
        <button type="button" className="gr-more" onClick={() => setShowAll(true)}>
          Show {lines.length - shown.length} more lines
        </button>
      )}
    </>
  );
}

function FileCard({
  file,
  head,
  newer,
  threads,
  draft,
  act,
  writable,
}: {
  file: DiffFile;
  head: string;
  newer?: boolean;
  threads: ReviewThread[];
  draft: DraftHandle;
  act: FilesActions;
  writable: boolean;
}) {
  const [open, setOpen] = useState(!file.viewed);
  const own = draft.comments.filter((c) => c.path === file.path);
  const drafts = own.filter((c) => c.head === head);
  const older = own.filter((c) => c.head !== head);

  const toggleViewed = () => {
    setOpen(file.viewed);
    void act.view(file, !file.viewed);
  };

  return (
    <section
      className={writable ? "gr-file" : "gr-file locked"}
      id={fileAnchor(file.path)}
    >
      <header>
        <h3>
          <Fold open={open} onClick={() => setOpen((prev) => !prev)}>
            <span>
              {file.was && <i>{file.was} to </i>}
              {file.path}
            </span>
          </Fold>
        </h3>
        {file.status !== "modified" && (
          <small className="text-xs text-muted-foreground">{file.status}</small>
        )}
        <Size of={file} />
        <label className="gr-viewed">
          <input
            type="checkbox"
            checked={file.viewed}
            disabled={Boolean(newer)}
            onChange={toggleViewed}
          />
          Viewed
        </label>
      </header>
      {open && (
        <div className="gr-file-body">
          {older.map((comment) => (
            <UnsentCard key={comment.id} comment={comment} drop={draft.drop} older />
          ))}
          {file.patch ? (
            <FileDiff
              file={file}
              head={head}
              threads={threads}
              drafts={drafts}
              draft={draft}
              act={act}
            />
          ) : (
            <>
              {threads.map((thread) => (
                <ThreadCard key={thread.id} thread={thread} act={act} />
              ))}
              <p className="gr-note">
                {file.status === "renamed"
                  ? "Moved without changes."
                  : "GitHub shows no diff for this file."}
              </p>
            </>
          )}
        </div>
      )}
    </section>
  );
}

export function FilesView({
  pr,
  draft,
  act,
  tree,
}: {
  pr: PullDetail;
  draft: DraftHandle;
  act: FilesActions;
  tree: boolean;
}) {
  const paths = new Set(pr.diffs.map((f) => f.path));

  return (
    <div className={tree ? "gr-files" : "gr-files alone"}>
      {tree && <FileTree files={pr.diffs} threads={pr.threads} />}
      <div>
        {pr.diffs.length < pr.files && (
          <AlertBox>GitHub lists only the first {pr.diffs.length} files here.</AlertBox>
        )}
        {pr.diffs.map((file) => (
          <FileCard
            key={pr.head + file.path}
            file={file}
            head={pr.head}
            newer={pr.newer}
            threads={pr.threads.filter((t) => t.path === file.path)}
            draft={draft}
            act={act}
            writable={pr.state === "OPEN"}
          />
        ))}
        {pr.threads
          .filter((t) => !paths.has(t.path))
          .map((thread) => (
            <ThreadCard key={thread.id} thread={thread} act={act} />
          ))}
        {draft.comments
          .filter((c) => !paths.has(c.path))
          .map((comment) => (
            <UnsentCard key={comment.id} comment={comment} drop={draft.drop} older />
          ))}
      </div>
    </div>
  );
}
