export type DiffRow =
  | { kind: "hunk"; text: string; line: number }
  | { kind: "added"; side: "RIGHT"; before?: undefined; after: number; line: number; text: string }
  | { kind: "removed"; side: "LEFT"; before: number; after?: undefined; line: number; text: string }
  | { kind: "same"; side: "RIGHT"; before: number; after: number; line: number; text: string };

export function parsePatchRows(patch: string): DiffRow[] {
  const found: DiffRow[] = [];
  let before = 0;
  let after = 0;
  for (const text of patch.split("\n")) {
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/.exec(text);
    if (hunk) {
      before = Number(hunk[1]);
      after = Number(hunk[2]);
      found.push({ kind: "hunk", text: hunk[3].trim(), line: after });
    } else if (text[0] === "+") {
      found.push({ kind: "added", side: "RIGHT", after, line: after++, text: text.slice(1) });
    } else if (text[0] === "-") {
      found.push({ kind: "removed", side: "LEFT", before, line: before++, text: text.slice(1) });
    } else if (text[0] === " ") {
      found.push({
        kind: "same",
        side: "RIGHT",
        before: before++,
        after,
        line: after++,
        text: text.slice(1),
      });
    }
  }
  return found;
}
