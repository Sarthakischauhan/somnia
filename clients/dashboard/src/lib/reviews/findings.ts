import type { FindingMeta, LiveReviewStatus, OverviewMeta, RawComment, RawReviewThread } from "./types.ts";

const VERDICTS: Array<[RegExp, OverviewMeta["verdict"]]> = [
  [/^All clear/, "safe"],
  [/to fix before merging$/, "block"],
  [/your call$/, "call"],
];

const ABOUT = /<!-- garmrr-about -->\n([^]*?)\n<!-- \/garmrr-about -->/;

export function botName(login = process.env.BOT_LOGIN): string {
  return (login || "garmrr[bot]").replace(/\[bot\]$/, "");
}

export function parseOverview(comments: RawComment[], bot: string): OverviewMeta | null {
  for (let i = comments.length - 1; i >= 0; i -= 1) {
    const { author, body, url } = comments[i];
    const marker = author?.login === bot ? /<!-- garmrr:([0-9a-f]+):\d+ -->/.exec(body) : null;
    if (!marker) continue;
    const headline = /^## 🐾 (.+)$/m.exec(body)?.[1] ?? "Reviewed";
    return {
      sha: marker[1],
      headline,
      url,
      about: ABOUT.exec(body)?.[1] ?? null,
      verdict: VERDICTS.find(([said]) => said.test(headline))?.[1] ?? "unsure",
    };
  }
  return null;
}

export function parseFinding(comment: RawComment | undefined, bot: string): FindingMeta | null {
  const body = comment?.author?.login === bot ? comment.body : null;
  const title = body ? /^\*\*(.+)\*\*$/.exec(body.split("\n", 1)[0])?.[1] : null;
  if (!body || !title) return null;
  const chips = body.split("\n\n")[1] ?? "";
  return {
    title,
    severity: /alt="High"/.test(chips) ? "high" : /alt="Medium"/.test(chips) ? "medium" : null,
    reproduced: /alt="Reproduced"/.test(chips),
    tested: /alt="Fix tested"/.test(chips),
    profile: /(?:alt="|<kbd>)([\w-]+) profile["<]/.exec(chips)?.[1] ?? null,
    model:
      (/\/chips\/(?!profile\/)[^/"]+\/([^"]+)\.svg"/.exec(chips) ??
        /<kbd>((?![^<]* profile<)[^<]+)<\/kbd>/.exec(chips))?.[1] ?? null,
  };
}

export interface FindingReaders {
  live: LiveReviewStatus | null;
  overview: OverviewMeta | null;
  finding: (thread: RawReviewThread) => FindingMeta | null;
  conversation: (thread: RawReviewThread) => string | null | undefined;
}

export function createReaders(
  bot: string,
  comments: RawComment[],
  status: LiveReviewStatus | null,
): FindingReaders {
  return {
    live: status,
    overview: parseOverview(comments, bot),
    finding: (thread) => parseFinding((thread.first ?? thread.comments)?.nodes[0], bot),
    conversation: (thread) => (thread.last ?? thread.comments)?.nodes.at(-1)?.author?.login,
  };
}
