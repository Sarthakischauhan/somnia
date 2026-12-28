const WORDS =
  "abstract and as assert async await break case catch class const continue def default defer del do elif else enum except export extends false False finally fn for from func function global go if impl implements import in interface is lambda let match mod mut new nil None nonlocal not null or package pass private protected pub public raise return select self static struct super switch this throw true True try type typeof undefined use var void while with yield";

const HASH = /\.(py|rb|sh|bash|ya?ml|toml|tf|ex|exs|r|pl)$|(^|\/)(Dockerfile|Makefile|\.env[^/]*|\.gitignore)$/i;
const PROSE = /\.(md|mdx|txt|rst|lock|csv)$/i;

function makeRegex(comment: string): RegExp {
  return new RegExp(
    `("(?:\\\\.|[^"\\\\])*"|'(?:\\\\.|[^'\\\\])*'|\`[^\`]*\`)|(${comment}.*$|/\\*.*?\\*/)|\\b(${WORDS.replaceAll(" ", "|")})\\b|\\b(\\d[\\d_.]*)\\b`,
    "g",
  );
}

const LIKE_C = makeRegex("//");
const LIKE_SHELL = makeRegex("(?:^|\\s)#");

export type TokenKind = "string" | "remark" | "word" | "number" | null;

export function highlightLine(text: string, path: string): Array<[TokenKind, string]> {
  if (PROSE.test(path) || text.length > 1000) return [[null, text]];
  const parts: Array<[TokenKind, string]> = [];
  let last = 0;
  for (const match of text.matchAll(HASH.test(path) ? LIKE_SHELL : LIKE_C)) {
    const index = match.index ?? 0;
    if (index > last) parts.push([null, text.slice(last, index)]);
    parts.push([
      match[1] ? "string" : match[2] ? "remark" : match[3] ? "word" : "number",
      match[0],
    ]);
    last = index + match[0].length;
  }
  if (last < text.length) parts.push([null, text.slice(last)]);
  return parts;
}
