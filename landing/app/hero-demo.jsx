'use client';

import { useEffect, useRef } from 'react';

// The real dashboard, served from public/app/. It stays one fixed desktop window at every
// screen size; the frame crops it (scaled to 0.8 on phones) instead of shrinking it to fit.
export default function HeroDemo() {
  const frame = useRef(null);

  useEffect(() => {
    // Focus inside the app can scroll the clipped frame sideways; keep it where it was put.
    const el = frame.current;
    const reset = () => { el.scrollLeft = 0; el.scrollTop = 0; };
    el.addEventListener('scroll', reset);
    return () => el.removeEventListener('scroll', reset);
  }, []);

  return (
    <div className="wrap glow">
      <div className="frame" ref={frame}>
        <iframe src="/app/sessions/" title="The Somnia dashboard with a sample workspace" loading="eager" />
      </div>
      <p className="caption"><span>The real dashboard, live. Click around.</span><span>Sample workspace</span></p>
    </div>
  );
}
