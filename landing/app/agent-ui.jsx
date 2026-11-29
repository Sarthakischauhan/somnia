'use client';

import { useState } from 'react';
import { agents, bootstrap } from './agents';

const glyphs = {
  terminal: <path d="M3 4.5 7 8l-4 3.5M8.5 12h5" />,
  code: <path d="M5.5 4.5 2 8l3.5 3.5M10.5 4.5 14 8l-3.5 3.5" />,
  bolt: <path d="M9 1.8 3.5 9h4L7 14.2 12.5 7h-4L9 1.8Z" />,
  wave: <path d="M2 8h1.5M5 5v6M8 3v10M11 5.5v5M14 8h-.5" />,
};

// Official logo if one was added to public/agents/, otherwise a plain line glyph.
export function Glyph({ agent, logos, basePath }) {
  return (
    <span className="glyph" aria-hidden="true">
      {logos[agent.id]
        ? <img src={`${basePath}/agents/${logos[agent.id]}`} alt="" />
        : <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">{glyphs[agent.glyph]}</svg>}
    </span>
  );
}

function Box({ label, code, next }) {
  const [status, setStatus] = useState('Copy');
  async function copy() {
    try { await navigator.clipboard.writeText(code); setStatus('Copied'); }
    catch { setStatus('Select to copy'); }
    setTimeout(() => setStatus('Copy'), 1800);
  }
  return (
    <div className="box">
      <div className="bar"><span>{label}</span><button type="button" onClick={copy} aria-label={`Copy: ${label}`}>{status}</button></div>
      <pre tabIndex={0}><code>{code}</code></pre>
      {next && <p className="next">{next}</p>}
    </div>
  );
}

export function AgentSetup({ logos, basePath }) {
  const [id, setId] = useState(agents[0].id);
  const agent = agents.find((a) => a.id === id);
  return (
    <div className="setup">
      <div>
        <p className="pick">Pick your agent</p>
        <div className="agents" role="group" aria-label="Agent">
          {agents.map((a) => (
            <button key={a.id} type="button" className="agent" aria-pressed={a.id === id} onClick={() => setId(a.id)}>
              <Glyph agent={a} logos={logos} basePath={basePath} />{a.title}
            </button>
          ))}
        </div>
      </div>
      <div className="steps">
        <Box label="1 · Install the CLI and sign in" code={bootstrap} />
        <Box label={`2 · Connect ${agent.title}`} code={agent.install} next={agent.next} />
      </div>
    </div>
  );
}
