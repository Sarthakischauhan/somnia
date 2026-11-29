// Agents Somnia connects to, with the setup commands from the plugin guides in /plugins.
// Official logos: drop an SVG named after the id into public/agents/ (e.g. public/agents/codex.svg)
// and it replaces the fallback glyph at build time.
export const repo = 'https://github.com/Sarthakischauhan/somnia';

export const bootstrap = "uv tool install 'somnia-agent[mcp] @ git+https://github.com/Sarthakischauhan/somnia#subdirectory=agent'\nsomnia-agent login --api-url https://your-somnia-api.example";

export const agents = [
  {
    id: 'claude-code', title: 'Claude Code', glyph: 'terminal',
    install: 'claude plugin marketplace add Sarthakischauhan/somnia\nclaude plugin install somnia@somnia',
    next: 'Check /hooks and /mcp, then /somnia:continue picks up the last handoff.',
  },
  {
    id: 'codex', title: 'Codex', glyph: 'code',
    install: './plugins/codex/install.sh',
    next: 'Run it from your Somnia checkout, approve the hooks in /hooks, and ask Codex to call continue_session.',
  },
  {
    id: 'grok', title: 'Grok Build', glyph: 'bolt',
    install: './plugins/grok/install.sh',
    next: 'Installs capture hooks and MCP. Ask Grok to call continue_session.',
  },
  {
    id: 'symphony', title: 'Symphony', glyph: 'wave',
    install: 'symphony plugins add ./plugins/symphony\nsymphony plugins enable somnia',
    next: 'Run /reload, then /somnia-resume on the same repo and branch.',
  },
];
