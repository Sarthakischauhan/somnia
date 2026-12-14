# Harness plugins

The integrations call the same CLI, [`somnia-agent`](../agent/README.md). Install it and
log in once per device, then follow the harness guide. For MCP clients (Cursor, VS Code,
Zed), chat apps, the REST API, and what each client cannot do, see the
[integration guide](../docs/integrations.md).

| Harness | Silent ingest | Session-start context | Checkpoints | MCP | Guide |
| --- | --- | --- | --- | --- | --- |
| Claude Code | PostToolUse, UserPromptSubmit, Stop, SessionEnd hooks | SessionStart `additionalContext` | Completed tools and turns, PreCompact, SessionEnd | `.mcp.json` + `/somnia:continue` | [claude-code](claude-code/README.md) |
| Codex | PostToolUse, Stop, SessionEnd hooks (+ prompts via UserPromptSubmit) | SessionStart + UserPromptSubmit `additionalContext` (lands as developer context) | Completed tools and turns, PreCompact, SessionEnd | `[mcp_servers.somnia]` | [codex](codex/README.md) |
| Grok Build | SessionStart, UserPromptSubmit, PostToolUse(+Failure), Stop, SessionEnd hooks | **Not possible via hooks** (stdout ignored); MCP `continue_session` + AGENTS.md instruction | Completed tools and turns, PreCompact, SessionEnd | `grok mcp add` | [grok](grok/README.md) |
| Symphony | Addon records prompts, completed tools and final replies | `somnia_resume` tool or `/somnia-resume` | Completed tools and runs | Native Symphony addon | [symphony](symphony/README.md) |

Retrieved memory is always wrapped as untrusted data and placed in a context suffix
(hook `additionalContext` or an MCP tool result), never in the system prompt.
