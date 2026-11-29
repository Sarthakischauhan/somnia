import MarkdownIt from 'markdown-it';
import hljs from 'highlight.js/lib/core';
import bash from 'highlight.js/lib/languages/bash';
import { AgentLoop, AgentSetup } from './agent-ui';
import { agents, bootstrap, repo } from './agents';
import Walkthrough from './walkthrough';

const basePath = process.env.NEXT_PUBLIC_BASE_PATH || '';

hljs.registerLanguage('bash', bash);
const markdown = new MarkdownIt({ highlight: (code) => hljs.highlight(code, { language: 'bash' }).value });
const snippets = Object.fromEntries([
  ['bootstrap', bootstrap], ...agents.map(a => [a.id, a.install]),
].map(([id, code]) => [id, markdown.render(`\`\`\`bash\n${code}\n\`\`\``)]));

const demoUrl = 'https://somnia-dashboard-demo.vercel.app/app/sessions/';

const flows = [
  { clip: 'handoff', title: 'Pick up on any machine', detail: 'Copy the resume prompt into the next agent. Goal, next step, files and git ref come with it.', label: 'Copying the resume prompt from a session handoff' },
  { clip: 'search', title: 'Search what your agents learned', detail: 'Facts, conventions, decisions and gotchas, filtered by repo, type or scope.', label: 'Searching memories for cache, then filtering to gotchas' },
  { clip: 'conflict', title: 'Contradictions come to you', detail: 'When two memories disagree, both stay until you choose.', label: 'Resolving a conflict by keeping the new memory' },
  { clip: 'dream', title: 'Dreams on a schedule', detail: 'Sessions consolidate into memories. Unused ones fade.', label: 'The dreaming runs table and queueing a dream run' },
];

export default function Page() {
  return (
    <>
      <header className="wrap">
        <nav aria-label="Main">
          <a className="logo" href="#top"><img src={`${basePath}/brand/icon.svg`} alt="" />Somnia</a>
          <div className="links">
            <a href="#features">Features</a>
            <a href="#setup">Setup</a>
            <a href={repo}>GitHub</a>
            <a className="btn sm" href="#setup">Get started</a>
          </div>
        </nav>
      </header>

      <main id="top">
        <section className="wrap hero">
          <h1>Memory for your coding agents</h1>
          <p>Somnia turns every session into memory while your agents sleep. The next one starts where the last one stopped.</p>
          <div className="row"><a className="btn" href="#setup">Get started</a><a className="ghost" href={repo}>View on GitHub &rarr;</a></div>
          <AgentLoop basePath={basePath} />
        </section>

        <div className="wrap">
          <div className="frame">
            <iframe src={demoUrl} title="Interactive Somnia sample dashboard" sandbox="allow-scripts allow-same-origin allow-forms" allow="clipboard-write" referrerPolicy="no-referrer" />
          </div>
          <p className="caption">Interactive sample workspace. Changes aren’t saved. <a href={demoUrl} target="_blank" rel="noopener noreferrer">Open in a new tab ↗</a></p>
        </div>

        <section className="wrap section" id="features">
          <h2>Built for the handoff.</h2>
          <p>Scroll through four short walkthroughs recorded in the Somnia dashboard.</p>
          <Walkthrough flows={flows} basePath={basePath} />
        </section>

        <section className="wrap section" id="setup">
          <h2>Connect an agent in a minute.</h2>
          <p>Install the CLI once, then add the plugin for each agent you use.</p>
          <AgentSetup snippets={snippets} basePath={basePath} />
        </section>

        <section className="wrap cta">
          <img src={`${basePath}/brand/icon.svg`} alt="" />
          <h2>Give your agents a memory.<br /><span>Tonight.</span></h2>
          <div className="row"><a className="btn" href="#setup">Get started</a><a className="ghost" href={repo}>View on GitHub &rarr;</a></div>
        </section>
      </main>

      <footer className="wrap">
        <span className="logo"><img src={`${basePath}/brand/icon.svg`} alt="" />Somnia</span>
        <span><a href="https://sarchauhan.dev">Built by Sarthak Chauhan</a> · <a href={repo}>GitHub</a></span>
      </footer>
    </>
  );
}
