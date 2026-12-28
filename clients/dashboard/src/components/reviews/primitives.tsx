"use client";

import {
  Check,
  ChevronDown,
  Circle,
  MessageSquare,
  Minus,
  X,
} from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { ago } from "@/lib/reviews/text";
import type {
  CheckItem,
  ChecksSummary,
  FindingMeta,
  Person,
  PullRow,
  Reviewer,
  ReviewerState,
} from "@/lib/reviews/types";

export function Avatar({ who, size = 22 }: { who: Pick<Person, "login" | "avatar">; size?: number }) {
  if (who.avatar) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        className="gr-avatar"
        src={who.avatar}
        width={size}
        height={size}
        alt=""
        loading="lazy"
      />
    );
  }
  return (
    <span
      className="gr-avatar"
      style={{ width: `${size}px`, height: `${size}px`, fontSize: `${Math.round(size * 0.42)}px` }}
      aria-hidden="true"
    >
      {who.login.slice(0, 2)}
    </span>
  );
}

export function Byline({ who, children }: { who: Person; children: ReactNode }) {
  return (
    <div className="gr-byline">
      <Avatar who={who} size={20} />
      <b>{who.login}</b>
      <small>{children}</small>
    </div>
  );
}

export function Chip({
  kind,
  children,
}: {
  kind?: "high" | "medium" | "proof" | null;
  children: ReactNode;
}) {
  return <span className={kind ? `gr-chip ${kind}` : "gr-chip"}>{children}</span>;
}

export function Fold({
  open,
  disabled,
  end,
  onClick,
  children,
}: {
  open: boolean;
  disabled?: boolean;
  end?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      className="gr-fold"
      aria-expanded={open}
      disabled={disabled}
      onClick={onClick}
    >
      {!end && <ChevronDown className="gr-chevron size-3.5 shrink-0" />}
      {children}
      {end && <ChevronDown className="gr-chevron size-3.5 shrink-0" />}
    </button>
  );
}

export function AlertBox({
  role,
  children,
}: {
  role?: "alert" | "status";
  children: ReactNode;
}) {
  return (
    <p className="gr-alert" role={role}>
      {children}
    </p>
  );
}

export function QuietPage({ children }: { children: ReactNode }) {
  return <div className="gr-quiet-page">{children}</div>;
}

export function FailedBox({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <div className="gr-quiet-page" role="alert">
      <p>{error.message}</p>
      <button type="button" className="gr-btn" onClick={retry}>
        Try again
      </button>
    </div>
  );
}

export function Prose({ html, finding }: { html: string; finding?: boolean }) {
  return (
    <div
      className={finding ? "gr-prose finding" : "gr-prose"}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

export function Field({
  label,
  hint = label,
  value,
  change,
  send,
  leave,
  focus,
  rows = 3,
}: {
  label: string;
  hint?: string;
  value: string;
  change: (value: string) => void;
  send: () => void;
  leave?: () => void;
  focus?: boolean;
  rows?: number;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (focus) ref.current?.focus();
  }, [focus]);

  return (
    <textarea
      ref={ref}
      className="gr-textarea"
      aria-label={label}
      placeholder={hint}
      rows={rows}
      value={value}
      onChange={(e) => change(e.target.value)}
      onKeyDown={(e) => {
        if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
          e.preventDefault();
          send();
        } else if (e.key === "Escape" && !value.trim()) {
          leave?.();
        }
      }}
    />
  );
}

export function Writer({
  label,
  actions,
  cancel,
}: {
  label: string;
  actions: Array<{ name: string; act: (text: string) => Promise<boolean> | boolean | void }>;
  cancel?: () => void;
}) {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);

  const run = async (act: (body: string) => Promise<boolean> | boolean | void) => {
    if (sending || !text.trim()) return;
    setSending(true);
    const result = await act(text);
    if (result !== false) setText("");
    setSending(false);
  };

  return (
    <div className="gr-writer">
      <Field
        label={label}
        value={text}
        change={setText}
        send={() => void run(actions[0].act)}
        leave={cancel}
        focus={Boolean(cancel)}
      />
      <div className="gr-acts">
        {cancel && (
          <button type="button" className="gr-btn quiet" onClick={cancel}>
            Cancel
          </button>
        )}
        {[...actions].reverse().map(({ name, act }, revIdx) => {
          const isPrimary = revIdx === actions.length - 1;
          return (
            <button
              key={name}
              type="button"
              className={isPrimary ? "gr-btn main" : "gr-btn"}
              disabled={sending || !text.trim()}
              onClick={() => void run(act)}
            >
              {name}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function Size({ of }: { of: { additions: number; deletions: number } }) {
  return (
    <span className="gr-size">
      <b>+{of.additions}</b> <s>−{of.deletions}</s>
    </span>
  );
}

const PASSED_STATES = new Set(["SUCCESS", "NEUTRAL", "SKIPPED"]);
const RUNNING_STATES = new Set(["QUEUED", "IN_PROGRESS", "PENDING", "WAITING", "REQUESTED", "EXPECTED"]);

function checkIconKind(state: string): "check" | "running" | "cross" {
  if (PASSED_STATES.has(state)) return "check";
  if (RUNNING_STATES.has(state)) return "running";
  return "cross";
}

function StatusGlyph({ kind, size = 14 }: { kind: "check" | "running" | "cross" | "talk" | "dash"; size?: number }) {
  if (kind === "check") return <Check size={size} strokeWidth={2.2} aria-hidden="true" />;
  if (kind === "cross") return <X size={size} strokeWidth={2.2} aria-hidden="true" />;
  if (kind === "talk") return <MessageSquare size={size} strokeWidth={2} aria-hidden="true" />;
  if (kind === "dash") return <Minus size={size} strokeWidth={2} aria-hidden="true" />;
  return <Circle size={size} strokeWidth={2} aria-hidden="true" />;
}

export function Checks({ checks }: { checks: ChecksSummary | null }) {
  if (!checks) {
    return (
      <span className="gr-checks none" title="No checks">
        <StatusGlyph kind="dash" size={14} />
      </span>
    );
  }
  const { failed, running, passed } = checks;
  const [kind, said]: ["cross" | "running" | "check", string] = failed
    ? ["cross", `${failed} failed`]
    : running
      ? ["running", `${running} running`]
      : ["check", `${passed} passed`];
  return (
    <span className={`gr-checks ${kind}`} title={`Checks: ${said}`}>
      <StatusGlyph kind={kind} size={14} />
      <span>{said}</span>
    </span>
  );
}

export function CheckList({ checks }: { checks: CheckItem[] }) {
  return (
    <ul className="gr-check-list">
      {checks.map((item, index) => {
        const kind = checkIconKind(item.state);
        return (
          <li key={`${item.name}-${index}`} className={kind}>
            <StatusGlyph kind={kind} size={14} />
            {item.url ? (
              <a href={item.url} target="_blank" rel="noopener noreferrer">
                {item.name}
              </a>
            ) : (
              <span>{item.name}</span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

const STANDING: Record<ReviewerState, ["check" | "cross" | "talk" | "running", string]> = {
  approved: ["check", "approved"],
  changes: ["cross", "asked for changes"],
  commented: ["talk", "commented"],
  asked: ["running", "has not reviewed yet"],
};

export function ReviewerBadge({ who, named }: { who: Reviewer; named?: boolean }) {
  const [glyph, standing] = STANDING[who.state];
  const said = standing + (who.current ? "" : ", on an older commit");
  const title = `${who.login} ${said}`;
  return (
    <span
      className={`gr-reviewer ${who.state}${who.current ? "" : " old"}`}
      title={title}
    >
      <Avatar who={who} />
      <i>
        <StatusGlyph kind={glyph} size={10} />
      </i>
      {named ? (
        <span className="text-[13px]">
          {who.login} <small className="text-muted-foreground">{said}</small>
        </span>
      ) : (
        <span className="sr-only">{title}</span>
      )}
    </span>
  );
}

export function SeverityChips({ finding }: { finding: FindingMeta }) {
  return (
    <span className="gr-chips">
      {finding.severity && <Chip kind={finding.severity}>{finding.severity}</Chip>}
      {finding.reproduced && <Chip kind="proof">reproduced</Chip>}
      {finding.tested && <Chip kind="proof">fix tested</Chip>}
      {finding.profile && <Chip>{finding.profile} profile</Chip>}
      {finding.model && <Chip>{finding.model}</Chip>}
    </span>
  );
}

const DOING_TEXT: Record<PullRow["garmrr"]["state"], string> = {
  reviewing: "Reviewing",
  stalled: "Stalled",
  queued: "Queued",
  behind: "On an older commit",
  failed: "Gave up",
  outdated: "New commits",
  none: "Not reviewed",
  safe: "All clear",
  unsure: "Partly checked",
  block: "Reviewed",
  call: "Reviewed",
};

const BUSY_STATES = new Set(["reviewing", "stalled", "queued", "behind"]);
const WORTH_SAYING = new Set(["reviewing", "stalled", "queued", "behind", "failed", "outdated"]);

export function isPullBusy(pr: PullRow): boolean {
  return BUSY_STATES.has(pr.garmrr.state);
}

export function doingLabel(pr: PullRow): string {
  return (
    DOING_TEXT[pr.garmrr.state] +
    (isPullBusy(pr) && pr.garmrr.since ? ` ${ago(pr.garmrr.since)}` : "")
  );
}

export function unsettledCount(pr: PullRow): number {
  return pr.findings.high + pr.findings.medium + pr.findings.other;
}

export function StateBadge({ pr }: { pr: PullRow }) {
  const { high, medium, other } = pr.findings;
  const { state } = pr.garmrr;
  return (
    <span className="gr-state">
      {high > 0 && <Chip kind="high">{high} high</Chip>}
      {medium > 0 && <Chip kind="medium">{medium} medium</Chip>}
      {other > 0 && <Chip>{other} open</Chip>}
      {(!unsettledCount(pr) || WORTH_SAYING.has(state)) && (
        <span className={`gr-doing ${state}`}>
          {state === "safe" && <Check size={14} strokeWidth={2.2} aria-hidden="true" />}
          {doingLabel(pr)}
        </span>
      )}
    </span>
  );
}
