'use client';

import { useEffect, useRef, useState } from 'react';

export default function Walkthrough({ flows, basePath }) {
  const [active, setActive] = useState(0);
  const stage = useRef(null);
  const chapters = useRef(null);

  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const stacked = window.matchMedia('(max-width: 900px)');
    const player = stage.current;
    const clips = Array.from(player.querySelectorAll('video'));
    const steps = Array.from(chapters.current.children);
    const inlineClips = steps.map(step => step.querySelector('.walk-inline'));
    let frame = 0;
    let current = 0;
    let playing = null;

    function playVisible(clip) {
      const target = !document.hidden && !motion.matches ? clip : null;
      if (target === playing) return;
      playing?.pause();
      playing = target;
      if (target) {
        target.muted = true;
        if (target.ended) target.currentTime = 0;
        target.play().catch(() => {}); // Keep the poster if the browser blocks playback.
      }
    }

    function update() {
      frame = 0;
      if (stacked.matches) {
        let target = null;
        let bestVisibility = 0;
        for (const clip of inlineClips) {
          const { top, bottom, height } = clip.getBoundingClientRect();
          const visible = Math.min(bottom, window.innerHeight) - Math.max(top, 0);
          const fraction = visible / Math.min(height, window.innerHeight);
          if (fraction >= 0.6 && fraction > bestVisibility) {
            bestVisibility = fraction;
            target = clip;
          }
        }
        playVisible(target);
        return;
      }
      const { top, bottom, height } = player.getBoundingClientRect();
      const viewport = window.innerHeight;
      const inView = Math.min(bottom, viewport) - Math.max(top, 0) >= height * 0.6;
      const readingLine = viewport * 0.12 + height * 0.5;
      const distances = steps.map(step => step.getBoundingClientRect().top - readingLine);
      let next = 0;
      distances.forEach((distance, i) => {
        if (distance <= 0) next = i;
      });
      distances.forEach((distance, i) => {
        const progress = Math.max(-1, Math.min(1, distance / (viewport * 0.52)));
        steps[i].style.setProperty('--chapter-opacity', 1 - Math.abs(progress) * 0.58);
        steps[i].style.setProperty('--chapter-offset', `${progress * 26}px`);
      });
      if (next !== current) {
        current = next;
        setActive(next);
      }

      playVisible(inView && distances[next] <= 0 ? clips[next] : null);
    }

    function schedule() {
      if (!frame) frame = requestAnimationFrame(update);
    }

    function visibilityChanged() {
      cancelAnimationFrame(frame);
      update();
    }

    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    document.addEventListener('visibilitychange', visibilityChanged);
    motion.addEventListener('change', schedule);
    schedule();
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
      document.removeEventListener('visibilitychange', visibilityChanged);
      motion.removeEventListener('change', schedule);
      playing?.pause();
    };
  }, []);

  return (
    <div className="walkthrough">
      <div className="walk-stage" ref={stage}>
        <div className="walk-player">
          {flows.map((f, i) => (
            <video key={f.clip} data-active={i === active} aria-hidden={i !== active} muted playsInline preload="none" poster={`${basePath}/demo/${f.clip}.webp`} width="960" height="540" aria-label={f.label}>
              <source src={`${basePath}/demo/${f.clip}.mp4`} type="video/mp4" />
            </video>
          ))}
        </div>
      </div>
      <div className="walk-chapters" ref={chapters}>
        {flows.map(f => (
          <article key={f.clip} className="walk-chapter">
            <div className="walk-copy"><h3>{f.title}</h3><p>{f.detail}</p></div>
            <video className="walk-inline" muted playsInline preload="none" poster={`${basePath}/demo/${f.clip}.webp`} width="960" height="540" aria-label={f.label}>
              <source src={`${basePath}/demo/${f.clip}.mp4`} type="video/mp4" />
            </video>
          </article>
        ))}
      </div>
    </div>
  );
}
