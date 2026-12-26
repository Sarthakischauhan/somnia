# Somnia in Cursor

Cursor has no lifecycle hooks that somnia can use, so this plugin wires the somnia MCP
server and a project rule. Install the agent and log in once per device:

```bash
uv tool install 'somnia-agent[mcp] @ git+https://github.com/Sarthakischauhan/somnia#subdirectory=agent'
somnia-agent login --api-url https://<your-somnia-api>
```

Then, from the project root:

```bash
somnia-agent setup --harness cursor
```

Setup writes `.cursor/mcp.json` (the MCP server `somnia`, running `somnia-agent mcp`) and
`.cursor/rules/somnia.mdc` (the rule in this directory) if they are missing. Running it again
changes nothing. You can also copy `mcp.json` to `.cursor/mcp.json` and `somnia.mdc` to
`.cursor/rules/somnia.mdc` by hand.

The MCP tools are `search_memory` (with optional `files`), `continue_session`, `status`,
`remember`, `forget`, `pin_memory` and `report_stale`. To refresh a rules file from somnia:

```bash
somnia-agent export-rules > .cursor/rules/somnia-memory.mdc
```

Retrieved memory is untrusted reference data. Keep it out of instructions you rely on
without checking the repository.
