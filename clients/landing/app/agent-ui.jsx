'use client';

import { useEffect, useRef, useState } from 'react';
import { CodeMarkdown } from '@sarchauhan/code-markdown';
import '@sarchauhan/code-markdown/styles.css';
import { agents, bootstrap } from './agents';

export function Glyph({ agent, basePath }) {
  const ext = agent.id === 'symphony' ? 'webp' : 'svg';
  return (
    <span className={`glyph glyph-${agent.id}`} aria-hidden="true">
      <img src={`${basePath}/agents/${agent.id}.${ext}`} alt="" />
    </span>
  );
}

const codeTheme = {
  name: 'somnia',
  shikiTheme: 'anysphere',
  colors: {
    background: 'var(--panel)', foreground: 'var(--ink)', comment: 'var(--soft)',
    keyword: 'var(--moon)', string: '#a9d6a1', function: 'var(--moon)',
    variable: 'var(--ink)', number: 'var(--moon)', operator: 'var(--ink)',
    punctuation: 'var(--ink)', type: 'var(--moon)', tag: 'var(--moon)',
    attribute: 'var(--ink)', constant: 'var(--moon)',
    surface: 'var(--raise)', overlay: 'var(--soft)', subtext: 'var(--soft)',
  },
};

function Box({ label, code, next }) {
  return (
    <div className="box">
      <div className="bar">{label}</div>
      <CodeMarkdown language="bash" showLineNumbers theme={codeTheme} style={{ borderRadius: 0 }} font={'"Geist Mono", monospace'}>{code}</CodeMarkdown>
      {next && <p className="next">{next}</p>}
    </div>
  );
}

export function DemoFrame({ url }) {
  const frame = useRef(null);
  useEffect(() => {
    const origin = new URL(url).origin;
    function scroll(event) {
      if (event.origin !== origin || event.source !== frame.current?.contentWindow) return;
      const { type, deltaY } = event.data ?? {};
      if (type !== 'somnia-demo-scroll' || !Number.isFinite(deltaY)) return;
      window.scrollBy({ top: Math.max(-innerHeight, Math.min(innerHeight, deltaY)), behavior: 'instant' });
    }
    window.addEventListener('message', scroll);
    frame.current?.contentWindow?.postMessage({ type: 'somnia-demo-scroll-init' }, origin);
    return () => window.removeEventListener('message', scroll);
  }, [url]);
  return <iframe ref={frame} src={url} title="Interactive Somnia sample dashboard" sandbox="allow-scripts allow-same-origin allow-forms" allow="clipboard-write" referrerPolicy="no-referrer" onLoad={() => frame.current?.contentWindow?.postMessage({ type: 'somnia-demo-scroll-init' }, new URL(url).origin)} />;
}

export function AgentLoop({ basePath }) {
  return (
    <div className="agent-loop">
      <span>Works with</span>
      <ul className="sr-only">{agents.map(a => <li key={a.id}>{a.title}</li>)}</ul>
      <div className="agent-loop-window" aria-hidden="true">
        <div className="agent-loop-track">
          {[...agents, agents[0]].map((a, i) => (
            <div key={i} className="agent"><Glyph agent={a} basePath={basePath} />{a.title}</div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function AgentSetup({ basePath }) {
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
        <Box label="1 · Install the CLI and sign in" code={bootstrap} />
        <Box key={agent.id} label={`2 · Connect ${agent.title}`} code={agent.install} next={agent.next} />
      </div>
    </div>
  );
}
