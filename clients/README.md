# Somnia Clients

User-facing and agent-facing applications that talk to the Somnia API.

## Feature Map

| Client | Stack | Responsibility | Feature Map |
| --- | --- | --- | --- |
| `agent/` | Python (`uv`, FastMCP) | `somnia-agent` CLI, hook spooler/uploader, MCP server, harness setup, rule export/import, git staleness verify | [agent/README.md](agent/README.md) |
| `dashboard/` | Next.js 16, React 19, Tailwind | Web UI for memories, pin/verify/forget, linked memories, project profiles, conflicts, sessions, dreaming, devices, usage | [dashboard/README.md](dashboard/README.md) |
| `landing/` | Next.js 16 | Public marketing & interactive walkthrough site | [landing/README.md](landing/README.md) |
