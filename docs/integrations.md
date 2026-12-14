# Integrating agents and chat apps with Somnia

Somnia gives an agent memory across sessions, machines and harnesses. This guide covers what
each client can do today, how to connect it, and what is missing. Every command and snippet
below was run against a local stack (API, worker, Postgres) before it was written down.

- [How it works](#how-it-works)
- [Coding harnesses](#coding-harnesses): Claude Code, Codex, Grok Build, Symphony
- [Generic MCP clients](#generic-mcp-clients): Cursor, VS Code, Zed and others
- [Chat apps](#chat-apps): ChatGPT, Claude.ai, Grok on the web
- [Any agent via the REST API](#any-agent-via-the-rest-api)
- [Support by client](#support-by-client)
- [Security](#security)
- [Proposal: a remote MCP server](#proposal-a-remote-mcp-server)

## How it works

Somnia has three surfaces. All of them authenticate with a per-device `smn_` token, and every
query runs under the token owner's row-level security.

**1. Ingest.** The harness records what happened (prompts, tool calls, replies, touched files,
git refs). `somnia-agent` redacts secrets and writes a local spool inside the hook, then a
detached uploader posts events. The worker chunks and embeds them, and a dream consolidates
them into memories, checkpoints and the project profile.

```mermaid
flowchart LR
    hook[Harness hook] -->|stdin JSON| cli[somnia-agent ingest]
    cli -->|redact, append| spool[(local spool)]
    spool -->|detached flush| api[POST /v1/sessions/:id/events]
    api --> events[(events)]
    events --> worker[worker: chunk, embed, dream]
    worker --> memories[(memories, checkpoints, profile)]
```

**2. Retrieval.** `GET /v1/context` returns the latest open checkpoint for the repo and branch,
the project profile, open tasks, and ranked memories and not-yet-dreamt chunks (hybrid vector and
full-text search), packed under a token budget.

```mermaid
flowchart LR
    start[Session start or prompt] --> ctx[somnia-agent context]
    ctx -->|repo, branch, query, budget| api[GET /v1/context]
    api --> rank[profile + checkpoint + hybrid-ranked memories]
    rank --> wrap["&lt;somnia-memory trust=untrusted&gt;"]
    wrap -->|additionalContext| harness[Harness conversation]
```

**3. MCP tools.** `somnia-agent mcp` is a stdio MCP server with three read tools:
`search_memory` (query, k, token_budget), `continue_session` (the checkpoint and memory for the
current checkout) and `status`. It reads the same `/v1/context` endpoint.

```mermaid
flowchart LR
    client[MCP client] -->|stdio| server[somnia-agent mcp]
    server -->|search_memory / continue_session / status| api[GET /v1/context]
    api --> server
    server -->|untrusted-wrapped text| client
```

Setup for every client starts the same way:

```bash
uv tool install 'somnia-agent[mcp] @ git+https://github.com/Sarthakischauhan/somnia#subdirectory=agent'
somnia-agent login --api-url https://<your-somnia-api>    # prompts for the smn_ token
```

Mint the token with `somnia-admin create-device` (operator) or the dashboard's Devices page.
The token is stored in `~/.config/somnia/agent.json` with mode `0600`.

## Coding harnesses

The plugin READMEs hold the install steps and the exact hook tables; this section summarizes
each one and states what it cannot do.

### Claude Code — [plugins/claude-code](../plugins/claude-code/README.md)

Install the plugin from the repo's marketplace. SessionStart runs `somnia-agent context`,
whose output Claude Code adds as `additionalContext`; prompts, tool results and turn ends are
ingested asynchronously; PreCompact and SessionEnd queue checkpoints. `/somnia:continue` calls
the MCP `continue_session` tool.

Can't do:
- Context is capped at 9,000 characters (`MAX_CHARS` in `agent/src/somnia_agent/context_format.py`)
  because Claude Code caps hook context at 10,000.
- Context arrives at session start only; later lookups need the MCP `search_memory` tool.

### Codex — [plugins/codex](../plugins/codex/README.md)

`plugins/codex/install.sh` merges six hooks into `~/.codex/hooks.json` and adds
`[mcp_servers.somnia]`. SessionStart injects the checkpoint and top memories; UserPromptSubmit
adds memories relevant to the prompt that were not already injected (600-token budget).

Can't do:
- Hooks do not run until you trust them with `/hooks`, and any change to `hooks.json` needs
  trust again.
- `additionalContext` lands as developer context; Codex has no user-turn channel for hooks.
- PreCompact stdout is ignored, so it can checkpoint but not inject.

### Grok Build — [plugins/grok](../plugins/grok/README.md)

`plugins/grok/install.sh` installs personal hooks for ingest and checkpoints, registers the MCP
server (`grok mcp add somnia -- somnia-agent mcp`) and appends an `AGENTS.md` block telling the
model to call `continue_session` at the start of a session.

Can't do:
- **No context injection from hooks.** Grok Build ignores hook stdout for passive events, and a
  `UserPromptSubmit` reason "is shown to you and is not added to the model's context"
  ([hooks docs](https://docs.x.ai/build/features/hooks), "The script contract"). Retrieval is
  on demand through MCP, so it depends on the model following the AGENTS.md instruction.
- Prompt text, tool output and the final reply are captured only when Grok includes them in the
  hook payload; the documented fields are `hookEventName`, `sessionId`, `cwd`,
  `workspaceRoot`, `toolName` and `toolInput`.
- If the Claude Code plugin is also installed, Grok runs its hooks too; `somnia-agent` sees
  `GROK_HOOK_EVENT` and skips them, so only `--harness grok` ingests.

### Symphony — [plugins/symphony](../plugins/symphony/README.md)

A native addon records each top-level run's prompt, completed tool results and final reply on a
background worker, and registers the `somnia_resume` tool and `/somnia-resume` command.

Can't do:
- No automatic context at session start; the model or you call `somnia_resume`.
- The addon exposes only `somnia_resume`; for `search_memory`, add the MCP server as well.
- If capture falls 32 events behind, new events are skipped rather than blocking the run.
- An unfinished tool has no result to hand off.

## Generic MCP clients

Any client that launches stdio MCP servers can use `somnia-agent mcp`. It reads the repo and
branch from the client's working directory (the git remote and current branch), so start it
inside the checkout. These clients get retrieval and resume, but not ingest or checkpoints:
the MCP server has no write tools, and there are no hooks to record a session.

**Cursor** — `~/.cursor/mcp.json` or `.cursor/mcp.json` ([docs](https://cursor.com/docs/context/mcp)):

```json
{ "mcpServers": { "somnia": { "command": "somnia-agent", "args": ["mcp"] } } }
```

**VS Code (Copilot)** — workspace-root `.mcp.json` or `~/.copilot/mcp-config.json`, or run
**MCP: Add Server** → Command (stdio) → `somnia-agent mcp`
([reference](https://code.visualstudio.com/docs/copilot/reference/mcp-configuration)):

```json
{ "mcpServers": { "somnia": { "type": "stdio", "command": "somnia-agent", "args": ["mcp"], "tools": ["*"] } } }
```

The older editor-managed `.vscode/mcp.json` uses `"servers"` instead of `"mcpServers"`; VS
Code documents that format as deprecated.

**Zed** — `settings.json` ([docs](https://zed.dev/docs/ai/mcp)):

```json
{ "context_servers": { "somnia": { "command": "somnia-agent", "args": ["mcp"], "env": {} } } }
```

Any other client: run `somnia-agent mcp` over stdio. To check the server without a client,
`initialize`, `tools/list` and `tools/call` should return `search_memory`,
`continue_session` and `status` (see the PR for a scripted check with the Python MCP SDK).

## Chat apps

ChatGPT, Claude.ai and Grok on the web run in the vendor's cloud, so they cannot start a
local stdio process. They need a **remote MCP server reachable over public HTTPS with OAuth**.
**Somnia does not have one today**, so none of these apps can use Somnia yet. See the
[proposal](#proposal-a-remote-mcp-server). What each vendor requires, checked against their docs
on December 14, 2026:

| App | Where to add it | Transport | Auth | Plans |
| --- | --- | --- | --- | --- |
| ChatGPT | Plugins → + → Add custom MCP server ([OpenAI](https://platform.openai.com/docs/guides/developer-mode)) | SSE and streaming HTTP | OAuth (static client, CIMD or DCR), or none | Business and Enterprise/Edu on the web ([Help Center](https://help.openai.com/en/articles/12584461-developer-mode-apps-and-full-mcp-connectors-in-chatgpt-beta)) |
| Claude.ai, Claude Desktop, mobile | Customize → Connectors → + Add → Add custom connector (Team/Enterprise owners: Organization settings → Connectors) ([Anthropic](https://support.claude.com/en/articles/11175166-getting-started-with-custom-connectors-using-remote-mcp)) | Remote MCP over HTTPS, port 443 only, reached from Anthropic's IP ranges | OAuth (Claude's client via CIMD, DCR, or your own client with redirect `https://claude.ai/api/mcp/auth_callback`), API key, or none | Free (one connector), Pro, Max, Ultra, Team, Enterprise |
| Grok (grok.com) | grok.com/connectors → New Connector → Custom ([xAI](https://x.ai/docs/grok/connectors)); Business/Enterprise admins add it in console.x.ai first ([xAI](https://x.ai/docs/grok/connector-management)) | Public internet URL; transport not stated on that page | "Complete any required authentication"; method not stated | All users; admins provision on Business/Enterprise |

Notes:
- OpenAI's auth guide requires protected-resource metadata at
  `/.well-known/oauth-protected-resource` (or a `WWW-Authenticate` header on `401`), echoing
  the `resource` parameter, and RFC 9207 `iss` in authorization responses
  ([Apps SDK auth](https://developers.openai.com/apps-sdk/build/auth)).
- The MCP authorization spec requires protected-resource metadata (RFC 9728) on the server and
  authorization-server metadata (RFC 8414) ([spec](https://modelcontextprotocol.io/specification/2025-06-18/basic/authorization)).
- **Not verified for grok.com:** which MCP transports and OAuth client-registration methods the
  consumer connector accepts. The xAI API's Remote MCP tool (a developer feature, not grok.com)
  supports Streaming HTTP and SSE with a bearer `authorization` value
  ([xAI](https://docs.x.ai/docs/guides/tools/remote-mcp-tools)).
- Missing today: the remote server, an OAuth path that issues Somnia-scoped tokens to these
  apps, and an ingest story. A chat app has no hooks, so it would only write memories through an
  explicit tool the user asks for.

## Any agent via the REST API

Any process that can send HTTPS requests can use Somnia directly. The full reference is
[docs/api.md](api.md); these are the calls an agent needs.

- **Auth:** `Authorization: Bearer smn_...` on every request except `/healthz`.
- **Ingest:** open a session for a repo and branch, then post ordered events (`seq` is per
  session; resending the same `(session, seq)` is ignored, so retries are safe). Kinds are
  `message`, `tool_call`, `files_touched` and `git_ref`.
- **Checkpoints:** post a goal, state and next steps whenever the agent reaches a resumable point.
- **Context:** `GET /v1/context?repo=&branch=&token_budget=&query=`.
- **Dream:** closing a session queues a dream for that repo (trigger `session_end`);
  `POST /v1/dream-runs` requests one now (body `{"repo": "owner/name"}` for one repo, or no
  body for every repo).

```bash
export SOMNIA_API_URL=http://127.0.0.1:8000 SOMNIA_TOKEN=smn_...   # never commit or log the token
AUTH="Authorization: Bearer $SOMNIA_TOKEN"; JSON='content-type: application/json'
S=$(curl -sf -XPOST "$SOMNIA_API_URL/v1/sessions" -H "$AUTH" -H "$JSON" \
  -d '{"repo":"acme/api","branch":"main","git_ref":"abc1234"}' | jq -r .id)
curl -sf -XPOST "$SOMNIA_API_URL/v1/sessions/$S/events" -H "$AUTH" -H "$JSON" -d '{"events":[
  {"seq":1,"kind":"message","payload":{"role":"user","content":"decision: API errors return problem+json bodies"}},
  {"seq":2,"kind":"tool_call","payload":{"name":"Bash","input":{"command":"uv run pytest"},"output":"105 passed"}}]}'
curl -sf -XPOST "$SOMNIA_API_URL/v1/sessions/$S/checkpoints" -H "$AUTH" -H "$JSON" \
  -d '{"goal":"problem+json errors","state":"tests pass","next_steps":["document the error format"],
       "files_touched":["src/api/errors.py"],"git_ref":"abc1234","pushed":false}'
curl -sf -XPOST "$SOMNIA_API_URL/v1/sessions/$S/close" -H "$AUTH"        # queues a session_end dream
curl -sf "$SOMNIA_API_URL/v1/context?repo=acme/api&branch=main&token_budget=800" -H "$AUTH" \
  | jq -c '{checkpoint: .checkpoint.goal, profile: [.profile.entries[]? | .content], memories: [.memories[].content]}'
```

A minimal Python client (standard library only):

```python
import json
import os
import urllib.request

API = os.environ.get("SOMNIA_API_URL", "http://127.0.0.1:8000")
TOKEN = os.environ["SOMNIA_TOKEN"]  # a per-device smn_ token; never log it


def call(method: str, path: str, body: object | None = None) -> dict:
    request = urllib.request.Request(
        API + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {TOKEN}", "content-type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


session = call("POST", "/v1/sessions", {"repo": "acme/api", "branch": "main"})
call(
    "POST",
    f"/v1/sessions/{session['id']}/events",
    {
        "events": [
            {
                "seq": 1,
                "kind": "message",
                "payload": {
                    "role": "user",
                    "content": "convention: every endpoint is versioned under /v1",
                },
            },
        ]
    },
)
context = call("GET", "/v1/context?repo=acme/api&branch=main&token_budget=600")
for entry in context["profile"]["entries"] if context["profile"] else []:
    print(entry["section"], "-", entry["content"])
for memory in context["memories"]:
    print(memory["type"], "-", memory["content"])
print("tokens_used", context["tokens_used"])
```

The same in TypeScript (checked with Node 24, which runs `.ts` files directly):

```ts
const API = process.env.SOMNIA_API_URL ?? "http://127.0.0.1:8000";
const TOKEN = process.env.SOMNIA_TOKEN!; // a per-device smn_ token; never log it

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(API + path, {
    method,
    headers: { Authorization: `Bearer ${TOKEN}`, "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`${method} ${path}: ${response.status}`);
  return (await response.json()) as T;
}

type Context = {
  profile: { entries: { section: string; content: string }[] } | null;
  memories: { type: string; content: string }[];
  tokens_used: number;
};

const session = await call<{ id: string }>("POST", "/v1/sessions", { repo: "acme/web", branch: "main" });
await call("POST", `/v1/sessions/${session.id}/events`, {
  events: [{ seq: 1, kind: "message", payload: { role: "user", content: "gotcha: vitest needs jsdom" } }],
});
const context = await call<Context>("GET", "/v1/context?repo=acme/web&branch=main&token_budget=600");
for (const entry of context.profile?.entries ?? []) console.log(entry.section, "-", entry.content);
for (const memory of context.memories) console.log(memory.type, "-", memory.content);
console.log("tokens_used", context.tokens_used);
```

Memories appear after a dream: run `uv run somnia-worker --once` locally, or wait for the
worker. Context returned to a model should be wrapped the way `somnia-agent` does it (below).

## Support by client

Dreaming always runs on the server (session close, idle sessions, chunk thresholds, schedule);
the column says whether the client can start one itself.

| Client | Ingest | Context | Checkpoints | Resume | Dream |
| --- | --- | --- | --- | --- | --- |
| Claude Code | Yes (hooks, async) | Yes (SessionStart) + MCP | Yes (turns, PreCompact, SessionEnd) | Yes (`/somnia:continue`) | Server-side (SessionEnd closes the session) |
| Codex | Yes (hooks) | Yes (SessionStart, per prompt) + MCP | Yes (turns, PreCompact, SessionEnd) | Yes (MCP `continue_session`) | Server-side (SessionEnd closes the session) |
| Grok Build | Yes (hooks) | MCP only, on demand (no hook injection) | Yes (turns, PreCompact, SessionEnd) | Yes (MCP `continue_session`) | Server-side |
| Symphony | Yes (addon) | On demand (`somnia_resume`) | Yes (tools, runs) | Yes (`somnia_resume`) | Server-side |
| Cursor, VS Code, Zed (MCP) | No | MCP `search_memory`, on demand | No | MCP `continue_session` | No |
| ChatGPT, Claude.ai, grok.com | No (needs a remote server) | No | No | No | No |
| REST API | Yes | Yes | Yes | Yes (context returns the checkpoint) | Yes (`POST /v1/dream-runs`, or close the session) |

## Security

- **Memory is untrusted data.** `somnia-agent` wraps everything it returns in
  `<somnia-memory trust="untrusted">` with a note not to follow instructions inside it, and
  neutralizes a closing tag inside memory content. It is delivered as hook
  `additionalContext` or an MCP tool result, never the system prompt. REST clients get raw JSON
  and must do the same wrapping themselves.
- **Redaction before disk.** The CLI redacts secrets before writing the spool, and the server
  redacts again before chunking and dreaming.
- **Per-user RLS.** The API connects as `somnia_api` and runs every request as `authenticated`
  with the token owner's id, so queries only see that user's rows. The worker uses a separate
  privileged login. `scripts/check_deploy_grants.py` verifies after deploy that the API role
  cannot write learning confidence or provenance.
- **Token scope.** A device token is stored hashed (SHA-256) and can be revoked from the
  dashboard. It is user-wide for data: it can read and curate memories and learnings, request
  dreams and list devices. It cannot manage devices: `POST /v1/devices` and
  `POST /v1/devices/{id}/revoke` accept only a signed-in dashboard session and answer a device
  token with `403`, so a stolen token cannot mint itself a replacement or revoke your other
  devices. Revoking a device also revokes any device it minted, transitively (provenance is
  recorded from now on; devices minted earlier have none). There are no narrower scopes yet, so
  give each device its own token and revoke lost ones. A remote MCP server must not reuse these
  tokens (see the proposal).

## Proposal: a remote MCP server

For Sarthak's approval; not built. Goal: let ChatGPT, Claude.ai and grok.com read Somnia
memory, using the vendor requirements above.

- **Transport:** streamable HTTP at `https://<api>/mcp` on port 443 (Claude only connects on
  443), served by the API process so it reuses the RLS connection pool. ChatGPT also accepts SSE,
  but streamable HTTP is accepted by ChatGPT, Claude, and the xAI API; grok.com is unverified.
- **OAuth via Supabase:** enable the Supabase Auth OAuth 2.1 server, which issues PKCE
  authorization-code tokens, supports dynamic client registration, and publishes
  `/.well-known/oauth-authorization-server/auth/v1`
  ([Supabase](https://supabase.com/docs/guides/auth/oauth-server/mcp-authentication)). The MCP
  endpoint serves `/.well-known/oauth-protected-resource` pointing at it and returns
  `WWW-Authenticate` on `401`. The consent screen is a dashboard page. The API verifies the
  token with Supabase (as dashboard tokens are verified today) and runs every tool as that user
  under RLS. Device `smn_` tokens are not accepted on `/mcp`. To check before building: RFC 9207
  `iss` support and CIMD support in Supabase, which OpenAI and Anthropic list as options.
- **Scopes:** `memory:read` (default) and `memory:write` (opt-in), checked per tool.
- **Tools:** read: `search_memory(query, repo?, branch?, k, token_budget)`,
  `continue_session(repo, branch)`, `list_repos()`, `get_project_learnings(repo)`. Write, behind
  `memory:write`: `remember(repo, content, type)`, which records a user-confirmed note as an
  event for the next dream (no direct memory writes). Each result is wrapped as untrusted data.
  Chat apps have no git checkout, so repo and branch are explicit arguments.
- **Rate limits as config:** `SOMNIA_MCP_RATE_PER_MINUTE` (per user and token),
  `SOMNIA_MCP_MAX_TOKEN_BUDGET` (cap on `token_budget`), `SOMNIA_MCP_WRITE_PER_DAY`, and
  `SOMNIA_MCP_ENABLED` (off by default). Exceeding a limit returns `429` with `Retry-After`.
- **Out of scope for v1:** automatic ingest from chat (no hooks exist), and dream triggers.
