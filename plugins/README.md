# Somnia Harness Plugins

Ready-to-wire hook, rule, and MCP configs for supported coding-agent harnesses. All plugins delegate to `somnia-agent` (`clients/agent/`).

## Feature Map

| Plugin | Harness | What It Ships |
| --- | --- | --- |
| `claude-code/` | Claude Code | `.claude-plugin/`, `.mcp.json`, `hooks/hooks.json`, `commands/continue.md` |
| `codex/` | OpenAI Codex | `hooks.json`, `mcp.toml`, `install.sh` |
| `cursor/` | Cursor | `mcp.json`, `somnia.mdc` memory rules |
| `grok/` | Grok CLI | `somnia-hooks.json`, `mcp.toml`, `grok-rules.md`, `install.sh` |
| `symphony/` | Symphony | `plugin.json`, `addons/somnia/` (context injection + memory tools) |

Install via `somnia-agent setup --harness <claude-code|codex|cursor|grok|symphony>` or follow each subdirectory's `README.md`.
