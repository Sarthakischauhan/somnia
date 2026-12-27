import type { PullRow, QueueSection } from "./types.ts";

export function count(n: number, noun: string): string {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

export function ago(at: string): string {
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(at).getTime()) / 60000));
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h`;
  return `${Math.floor(minutes / 1440)}d`;
}

export function pullPath(target: { repo: string; number: number }, tab?: "overview" | "files"): string {
  return `/reviews/${target.repo}/pull/${target.number}${tab === "files" ? "/files" : ""}`;
}

export function narrowSections(sections: QueueSection[], search: string, repo: string): QueueSection[] {
  const wanted = search.trim().toLowerCase();
  const fits = (pr: PullRow) =>
    (!repo || pr.repo === repo) &&
    `${pr.title} ${pr.repo} #${pr.number} ${pr.author.login} ${pr.branch}`.toLowerCase().includes(wanted);
  return sections.map((section) => ({ ...section, pulls: section.pulls.filter(fits) }));
}
