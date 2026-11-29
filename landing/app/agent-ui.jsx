'use client';

import { useState } from 'react';
import { agents, bootstrap } from './agents';

export function Glyph({ agent, basePath }) {
  const ext = agent.id === 'symphony' ? 'webp' : 'svg';
  return (
    <span className={`glyph glyph-${agent.id}`} aria-hidden="true">
      <img src={`${basePath}/agents/${agent.id}.${ext}`} alt="" />
    </span>
  );
}

function Box({ label, code, html, next }) {
  const [status, setStatus] = useState('Copy');
  async function copy() {
    try { await navigator.clipboard.writeText(code); setStatus('Copied'); }
    catch { setStatus('Select to copy'); }
    setTimeout(() => setStatus('Copy'), 1800);
  }
  return (
    <div className="box">
      <div className="bar"><span>{label}</span><button type="button" onClick={copy} aria-label={`Copy: ${label}`}>{status}</button></div>
      <div className="snippet" dangerouslySetInnerHTML={{ __html: html }} />
      {next && <p className="next">{next}</p>}
    </div>
  );
}

export function AgentLoop({ basePath }) {
  const [paused, setPaused] = useState(false);
  return (
    <div className="agent-loop" data-paused={paused}>
      <span>Works with</span>
      <ul className="sr-only">{agents.map(a => <li key={a.id}>{a.title}</li>)}</ul>
      <div className="agent-loop-window" aria-hidden="true">
        <div className="agent-loop-track">
          {[...agents, agents[0]].map((a, i) => (
            <div key={i} className="agent"><Glyph agent={a} basePath={basePath} />{a.title}</div>
          ))}
        </div>
      </div>
      <button type="button" className="agent-loop-toggle" onClick={() => setPaused(!paused)}>{paused ? 'Resume' : 'Pause'}<span className="sr-only"> agent animation</span></button>
    </div>
  );
}

export function DashboardPreview({ basePath, demoUrl }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="wrap glow">
      <div className={open ? 'frame frame-live' : 'frame'}>
        {open ? (
          <iframe src={demoUrl} title="Interactive Somnia sample dashboard" sandbox="allow-scripts allow-same-origin allow-forms" referrerPolicy="no-referrer" />
        ) : (
          <img src={`${basePath}/demo/sessions.webp`} width="1280" height="800" fetchPriority="high" alt="Somnia dashboard showing session handoffs in a sample workspace" />
        )}
      </div>
      <div className="caption">
        <span>Session handoffs in a sample workspace</span>
        {demoUrl && <button type="button" className="btn sm" aria-expanded={open} onClick={() => {
          if (new URL(demoUrl).origin !== window.location.origin) setOpen(!open);
        }}>{open ? 'Close live demo' : 'Try the live dashboard'}</button>}
      </div>
    </div>
  );
}

export function AgentSetup({ snippets, basePath }) {
  const [id, setId] = useState(agents[0].id);
  const agent = agents.find((a) => a.id === id);
  return (
    <div className="setup">
      <div>
        <p className="pick">Pick your agent</p>
        <div className="agents" role="group" aria-label="Agent">
          {agents.map((a) => (
            <button key={a.id} type="button" className="agent" aria-pressed={a.id === id} onClick={() => setId(a.id)}>
              <Glyph agent={a} basePath={basePath} />{a.title}
            </button>
          ))}
        </div>
      </div>
      <div className="steps">
        <Box label="1 · Install the CLI and sign in" code={bootstrap} html={snippets.bootstrap} />
        <Box key={agent.id} label={`2 · Connect ${agent.title}`} code={agent.install} html={snippets[agent.id]} next={agent.next} />
      </div>
    </div>
  );
}
