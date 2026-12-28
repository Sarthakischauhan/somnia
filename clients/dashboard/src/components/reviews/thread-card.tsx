"use client";

import { useState } from "react";

import { ago } from "@/lib/reviews/text";
import type { DraftComment, ReviewThread } from "@/lib/reviews/types";
import { Avatar, Byline, Fold, Prose, SeverityChips, Writer } from "./primitives";

export function threadAnchor(id: string): string {
  return `thread-${id}`;
}

function threadPlace(thread: ReviewThread): string {
  if (thread.late) return "Added after you opened this";
  if (thread.line) return "";
  if (!thread.outdated) return "On the whole file";
  return `On an older version${thread.was ? `, line ${thread.was}` : ""}`;
}

export interface ThreadActions {
  reply: (thread: ReviewThread, body: string) => Promise<boolean>;
  resolve: (thread: ReviewThread) => Promise<boolean>;
}

export function ThreadCard({ thread, act }: { thread: ReviewThread; act: ThreadActions }) {
  const { id, comments, finding, resolved, canReply, canResolve } = thread;
  const first = comments[0];
  const [override, setOverride] = useState<{ resolved: boolean; open: boolean } | null>(null);
  const [replying, setReplying] = useState(false);
  const open = override && override.resolved === resolved ? override.open : !resolved;

  const reply = async (text: string) => {
    const sent = await act.reply(thread, text);
    if (sent) setReplying(false);
    return sent;
  };

  return (
    <article
      className={resolved ? "gr-thread done" : "gr-thread"}
      id={threadAnchor(id)}
      tabIndex={-1}
    >
      <Fold
        open={open}
        end
        onClick={() => setOverride({ resolved, open: !open })}
      >
        {first && <Avatar who={first.author} />}
        <b>
          {finding?.title ?? first?.author.login}
          {!open && !finding && first && <span>{first.text}</span>}
        </b>
        <small>{resolved ? "Resolved" : threadPlace(thread)}</small>
      </Fold>
      {open && (
        <div className="gr-talk">
          {comments.map((comment, idx) => (
            <div key={comment.id} className="gr-comment">
              {idx === 0 && finding ? (
                <SeverityChips finding={finding} />
              ) : (
                <Byline who={comment.author}>{ago(comment.at)}</Byline>
              )}
              <Prose html={comment.html} finding={Boolean(idx === 0 && finding)} />
            </div>
          ))}
          {replying ? (
            <Writer
              label="Reply"
              cancel={() => setReplying(false)}
              actions={[{ name: "Reply", act: reply }]}
            />
          ) : (
            <div className="gr-acts">
              {canResolve && (
                <button
                  type="button"
                  className="gr-btn quiet"
                  onClick={() => void act.resolve(thread)}
                >
                  {resolved ? "Open again" : "Resolve"}
                </button>
              )}
              {canReply && (
                <button
                  type="button"
                  className="gr-btn"
                  onClick={() => setReplying(true)}
                >
                  Reply
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </article>
  );
}

function commentLines(comment: DraftComment): string {
  return comment.start ? `lines ${comment.start} to ${comment.line}` : `line ${comment.line}`;
}

export function UnsentCard({
  comment,
  drop,
  older,
}: {
  comment: DraftComment;
  drop: (...gone: DraftComment[]) => void;
  older?: boolean;
}) {
  return (
    <article className="gr-thread unsent">
      <div className="gr-talk">
        <div className="gr-byline">
          <b>You</b>
          <small>
            Not sent yet
            {older
              ? `, for ${commentLines(comment)} of ${comment.path} on an older commit`
              : comment.start
                ? `, ${commentLines(comment)}`
                : ""}
          </small>
          <button
            type="button"
            className="gr-btn quiet"
            onClick={() => drop(comment)}
          >
            Remove
          </button>
        </div>
        <p>{comment.body}</p>
      </div>
    </article>
  );
}
