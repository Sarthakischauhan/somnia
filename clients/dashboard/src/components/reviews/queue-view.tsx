"use client";

import { ChevronDown, GitPullRequest } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { connectGitHubForReviews } from "@/lib/auth-actions";
import { ago, count, pullPath } from "@/lib/reviews/text";
import type { PullRow, QueueSection } from "@/lib/reviews/types";
import { GarmrrDog } from "./dog";
import {
  AlertBox,
  Avatar,
  Checks,
  FailedBox,
  Fold,
  QuietPage,
  ReviewerBadge,
  Size,
  StateBadge,
  doingLabel,
  isPullBusy,
} from "./primitives";
import { useReviewsContext } from "./reviews-context";

const FOLDED_BY_DEFAULT = new Set(["drafts", "merged"]);
const MOST_FACES = 4;

function PullRowItem({ pr }: { pr: PullRow }) {
  return (
    <Link className="gr-row" href={pullPath(pr)}>
      <Avatar who={pr.author} size={26} />
      <span className="gr-what">
        <b>{pr.title}</b>
        <small>
          {pr.repo.split("/")[1]} #{pr.number}
          <i>·</i>
          {pr.author.login}
          {pr.why && (
            <>
              <i>·</i>
              <em>{pr.why}</em>
            </>
          )}
        </small>
      </span>
      <StateBadge pr={pr} />
      <Checks checks={pr.checks} />
      <span className="gr-people">
        {pr.reviewers.slice(0, MOST_FACES).map((who) => (
          <ReviewerBadge key={who.login} who={who} />
        ))}
      </span>
      <Size of={pr} />
      <time dateTime={pr.updated}>{ago(pr.updated)}</time>
    </Link>
  );
}

function QueueSectionCard({
  section,
  searching,
}: {
  section: QueueSection;
  searching: boolean;
}) {
  const [open, setOpen] = useState(!FOLDED_BY_DEFAULT.has(section.id));
  const shown = section.pulls.length > 0 && (open || searching);

  return (
    <section
      id={section.id}
      className={section.pulls.length ? "gr-section" : "gr-section empty"}
    >
      <h2>
        <Fold
          open={shown}
          disabled={!section.pulls.length}
          onClick={() => setOpen((prev) => !prev)}
        >
          <span>{section.title}</span>
          <small>{section.pulls.length || "Nothing here"}</small>
        </Fold>
      </h2>
      {shown && section.pulls.map((pr) => <PullRowItem key={pullPath(pr)} pr={pr} />)}
    </section>
  );
}

function WatchCard({ pulls }: { pulls: PullRow[] }) {
  const active = pulls.filter(isPullBusy);
  return (
    <aside className="gr-watch">
      <GarmrrDog size={54} pose={active.length ? "awake" : "asleep"} />
      <div>
        <h2>
          {active.length
            ? `garmrr is on ${count(active.length, "pull request")}`
            : "garmrr is resting"}
        </h2>
        {active.length ? (
          <ul>
            {active.map((pr) => (
              <li key={pullPath(pr)}>
                <Link href={pullPath(pr)}>
                  {pr.repo.split("/")[1]} #{pr.number}
                </Link>
                <span>{doingLabel(pr)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p>It wakes on the next push.</p>
        )}
      </div>
    </aside>
  );
}

function ConnectGitHubState() {
  const { error } = useReviewsContext();
  const isSetup = error?.code === "github-setup";

  return (
    <div className="gr-quiet-page">
      <GarmrrDog size={72} pose="awake" />
      <h1 className="text-2xl font-semibold tracking-tight text-foreground">
        Watch pull requests in Somnia
      </h1>
      <p className="max-w-md text-sm text-muted-foreground">
        {isSetup
          ? "Configure GITHUB_SESSION_SECRET (32+ chars) for OAuth cookies, GITHUB_TOKEN for a personal access token, or GARMRR_SAMPLE=true for sample data."
          : "Every open pull request across your repositories — whose turn it is, what garmrr found, and inline review & merge actions under your GitHub account."}
      </p>
      <div className="flex flex-wrap items-center justify-center gap-3 pt-1">
        {error?.canConnectApp && (
          <a className="gr-btn main" href="/api/reviews/auth/login?to=/reviews">
            <GitPullRequest size={15} />
            Connect GitHub App
          </a>
        )}
        {error?.canReconnectSupabase && (
          <form action={connectGitHubForReviews}>
            <button type="submit" className={error.canConnectApp ? "gr-btn" : "gr-btn main"}>
              <GitPullRequest size={15} />
              Authorize GitHub PR access
            </button>
          </form>
        )}
      </div>
    </div>
  );
}

export function QueueView() {
  const { data, error, loading, refresh, search, repo, setRepo, sections } = useReviewsContext();

  if (!data) {
    if (error?.code === "github-connect" || error?.code === "github-setup" || error?.status === 401) {
      return <ConnectGitHubState />;
    }
    if (error) return <FailedBox error={error} retry={() => void refresh()} />;
    return <QuietPage>{loading ? "Fetching your pull requests…" : "No pull requests yet."}</QuietPage>;
  }

  const searching = search.trim() !== "";
  const hasMatches = sections.some((s) => s.pulls.length > 0);
  const allPulls = data.sections.flatMap((s) => s.pulls);

  const jump = (id: string) => (e: React.MouseEvent<HTMLAnchorElement>) => {
    e.preventDefault();
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <div className="gr-inbox">
      <nav className="gr-inbox-side" aria-label="Review queue filters">
        <label className="gr-pick">
          <span className="sr-only">Repository</span>
          <select value={repo} onChange={(e) => setRepo(e.target.value)}>
            <option value="">All repositories</option>
            {data.repositories.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
          <ChevronDown size={15} aria-hidden="true" />
        </label>

        <ul>
          {sections.map(({ id, title, pulls }) => (
            <li key={id}>
              <a
                href={`#${id}`}
                className={pulls.length ? undefined : "none"}
                onClick={jump(id)}
              >
                <span>{title}</span>
                <small>{pulls.length}</small>
              </a>
            </li>
          ))}
        </ul>

        <WatchCard pulls={allPulls} />
      </nav>

      <div className="gr-sections">
        <h1 className="sr-only">Review queue</h1>
        {error && (
          <AlertBox role="alert">
            {error.message}. This is what the queue looked like before.
          </AlertBox>
        )}
        {data.checksHidden && (
          <AlertBox>
            GitHub did not allow reading commit checks for this token. Grant Checks &amp; Commit
            statuses read permission to see CI status here.
          </AlertBox>
        )}
        {(data.left.length > 0 || data.more.length > 0) && (
          <AlertBox>
            Not everything fits.
            {data.left.length > 0 && ` Left out ${data.left.length} repositories without recent pushes.`}
            {data.more.length > 0 && ` Only the newest 40 pull requests of ${data.more.join(", ")} are here.`}
          </AlertBox>
        )}
        {searching && !hasMatches ? (
          <QuietPage>No pull request matches that.</QuietPage>
        ) : (
          sections.map((section) => (
            <QueueSectionCard key={section.id} section={section} searching={searching} />
          ))
        )}
      </div>
    </div>
  );
}
