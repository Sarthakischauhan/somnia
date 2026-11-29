'use client';

import { useEffect, useRef, useState } from 'react';

export default function Walkthrough({ flows, basePath }) {
  const [active, setActive] = useState(0);
  const stage = useRef(null);
  const chapters = useRef(null);
  const videos = useRef(null);
  const visible = useRef(false);
  const current = useRef(0);

  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const player = stage.current;
    const clips = Array.from(videos.current.querySelectorAll('video'));
    const steps = Array.from(chapters.current.children);
    let frame = 0;
    let playbackFrame = 0;

    function update() {
      frame = 0;
      const { top, bottom, height } = player.getBoundingClientRect();
      const viewport = window.innerHeight;
      const inView = Math.min(bottom, viewport) - Math.max(top, 0) >= height * 0.6;
      const readingLine = viewport * 0.62;
      let next = 0;
      for (let i = 1; i < steps.length; i++) {
        if (steps[i].getBoundingClientRect().top <= readingLine) next = i;
      }
      if (next !== current.current || !inView || document.hidden) clips[current.current].pause();
      if (next !== current.current) {
        current.current = next;
        setActive(next);
      }
      visible.current = inView && !document.hidden;
      play();
    }

    // Play only on entering the stage or changing chapters, not on every scroll tick.
    let played = null;
    function play() {
      const next = visible.current && !motion.matches ? current.current : null;
      if (next === played) return;
      cancelAnimationFrame(playbackFrame);
      if (played !== null) clips[played].pause();
      played = next;
      if (next !== null) {
        playbackFrame = requestAnimationFrame(() => {
          clips[next].muted = true;
          clips[next].play().catch(() => {}); // Native controls are available if autoplay is blocked.
        });
      }
    }

    function schedule() {
      if (!frame) frame = requestAnimationFrame(update);
    }

    function visibilityChanged() {
      if (document.hidden) clips[current.current].pause();
      update();
    }

    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    document.addEventListener('visibilitychange', visibilityChanged);
    motion.addEventListener('change', schedule);
    schedule();
    return () => {
      cancelAnimationFrame(frame);
      cancelAnimationFrame(playbackFrame);
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
      document.removeEventListener('visibilitychange', visibilityChanged);
      motion.removeEventListener('change', schedule);
      clips.forEach(clip => clip.pause());
    };
  }, []);

  return (
    <div className="walkthrough">
      <div className="walk-stage" ref={stage}>
        <div className="walk-player" ref={videos}>
          {flows.map((f, i) => (
            <video key={f.clip} hidden={i !== active} controls muted playsInline preload="none" poster={`${basePath}/demo/${f.clip}.webp`} width="960" height="540" aria-label={f.label}>
              <source src={`${basePath}/demo/${f.clip}.mp4`} type="video/mp4" />
              <a href={`${basePath}/demo/${f.clip}.mp4`}>Download the walkthrough</a>
            </video>
          ))}
        </div>
        <nav className="walk-nav" aria-label="Walkthrough chapters">
          {flows.map((f, i) => (
            <a key={f.clip} href={`#walk-${f.clip}`} aria-current={i === active ? 'step' : undefined} aria-label={f.title}>
              {String(i + 1).padStart(2, '0')}
            </a>
          ))}
        </nav>
      </div>
      <div className="walk-chapters" ref={chapters}>
        {flows.map((f, i) => (
          <article key={f.clip} id={`walk-${f.clip}`} className="walk-chapter" data-active={i === active}>
            <span aria-hidden="true">{String(i + 1).padStart(2, '0')} / 04</span>
            <h3>{f.title}</h3>
            <p>{f.detail}</p>
          </article>
        ))}
      </div>
    </div>
  );
}
