import fs from 'node:fs';
import path from 'node:path';
import { AgentSetup, Glyph } from './agent-ui';
import { agents, repo } from './agents';

const basePath = process.env.NEXT_PUBLIC_BASE_PATH || '';

// Official agent logos, when present in public/agents/ (checked at build time).
function findLogos() {
  const dir = path.join(process.cwd(), 'public', 'agents');
  const files = fs.existsSync(dir) ? fs.readdirSync(dir) : [];
  return Object.fromEntries(agents.flatMap((a) => {
    const file = files.find((f) => f.replace(/\.(svg|png|webp)$/, '') === a.id);
    return file ? [[a.id, file]] : [];
  }));
}

const flows = [
  { clip: 'handoff', title: 'Pick up on any machine', detail: 'Copy the resume prompt into the next agent. Goal, next step, files and git ref come with it.', label: 'Copying the resume prompt from a session handoff' },
  { clip: 'search', title: 'Search what your agents learned', detail: 'Facts, conventions, decisions and gotchas, filtered by repo, type or scope.', label: 'Searching memories for cache, then filtering to gotchas' },
  { clip: 'conflict', title: 'Contradictions come to you', detail: 'When two memories disagree, both stay until you choose.', label: 'Resolving a conflict by keeping the new memory' },
  { clip: 'dream', title: 'Dreams on a schedule', detail: 'Sessions consolidate into memories. Unused ones fade.', label: 'The dreaming runs table and queueing a dream run' },
];

export default function Page() {
  const logos = findLogos();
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
          <div className="agents">
            <span>Works with</span>
            {agents.map((a) => (
              <a key={a.id} className="agent" href="#setup"><Glyph agent={a} logos={logos} basePath={basePath} />{a.title}</a>
            ))}
          </div>
        </section>

        <div className="wrap glow">
          <div className="frame">
            <img src={`${basePath}/demo/sessions.webp`} width="1280" height="800" fetchPriority="high" alt="Somnia dashboard showing session handoffs in a sample workspace" />
          </div>
          <p className="caption">Session handoffs in a sample workspace</p>
        </div>

        <section className="wrap section" id="features">
          <h2>Built for the handoff.</h2>
          <p>Watch four short walkthroughs recorded in the Somnia dashboard.</p>
          <div className="grid">
            {flows.map((f) => (
              <article className="card" key={f.clip}>
                <div className="txt"><h3>{f.title}</h3><p>{f.detail}</p></div>
                <video controls playsInline preload="none" poster={`${basePath}/demo/${f.clip}.webp`} width="960" height="540" aria-label={f.label}>
                  <source src={`${basePath}/demo/${f.clip}.mp4`} type="video/mp4" />
                  <a href={`${basePath}/demo/${f.clip}.mp4`}>Download the walkthrough</a>
                </video>
              </article>
            ))}
          </div>
        </section>

        <section className="wrap section" id="setup">
          <h2>Connect an agent in a minute.</h2>
          <p>Install the CLI once, then add the plugin for each agent you use.</p>
          <AgentSetup logos={logos} basePath={basePath} />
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
