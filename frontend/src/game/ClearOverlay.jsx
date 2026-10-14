import React, { useEffect, useRef } from 'react';
import './clearOverlay.css';

function Candy() {
  return <svg viewBox="40 178 560 292" aria-hidden="true"><image href="/assets/ui/top-hud-icons-v1.png" width="1254" height="1254" /></svg>;
}

const colors = ['#ffd374', '#b66ef3', '#f58aaf', '#75cabc'];
const particles = [-1, 1].flatMap(side => Array.from({ length: 24 }, (_, i) => ({
  side, i, candy: i < 5, ribbon: i >= 5 && i < 10,
  size: i < 5 ? 96 + i % 3 * 18 : i < 10 ? 28 : 6 + i % 3 * 3,
})));

function CandyBurst({ startedAt }) {
  const ref = useRef(null);
  useEffect(() => {
    // Match the server clear transition; reconnects and HUD updates never replay it.
    if (startedAt == null || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const elapsed = Math.max(0, performance.now() - startedAt);
    if (elapsed >= 2800) return;
    const animations = particles.map((p, index) => {
      const seed = (p.i * 17 + 9) % 31 / 31;
      const frames = Array.from({ length: 57 }, (_, step) => {
        const t = step * .05, u = t - .14 - p.i % 5 * .028 - (p.side === 1 ? .1 : 0);
        const travel = (1 - Math.exp(-Math.max(0, u) * 1.2)) / 1.2 * 1.65;
        const x = (p.side === -1 ? 95 : 1505) - p.side * (115 + seed * 235) * travel;
        const y = 735 + (-670 - (p.i * 11 % 29) / 29 * 320) * u + .5 * (780 + seed * 70) * u * u;
        const rotation = p.candy ? [-28, 16, -12, 30, -5][p.i] * p.side : p.i * 43;
        const spin = (p.i % 2 === 0 ? 1 : -1) * (p.candy ? 32 + seed * 28 : 90 + seed * 110);
        const bounce = p.candy ? Math.sin(Math.max(0, u) * 17) * Math.exp(-Math.max(0, u) * 5) * .13 : 0;
        const grow = p.candy ? .72 + .28 * Math.min(1, Math.max(0, u) / .16) : 1;
        return {
          opacity: u < 0 ? 0 : Math.min(1, u / .07, Math.max(0, (2.3 - u) / .45)),
          transform: `translate(${x / 16}cqw, ${y / 16}cqw) translate(-50%, -50%) rotate(${rotation + spin * u + (p.candy ? Math.sin(u * 5 + index) * 12 : 0)}deg) scale(${grow + bounce}, ${grow - bounce * .6})`,
        };
      });
      const animation = ref.current.children[index].animate(frames, { duration: 2800, fill: 'both' });
      animation.currentTime = elapsed;
      return animation;
    });
    return () => animations.forEach(animation => animation.cancel());
  }, [startedAt]);
  return <div ref={ref} className="pr-clear-burst" aria-hidden="true">{particles.map((p, i) =>
    <div key={i} className={`pr-clear-particle ${p.candy ? 'candy' : p.ribbon ? 'ribbon' : 'confetti'}`}
      style={{ width: `${p.size / 16}cqw`, height: `${p.size * (p.candy ? .54 : p.ribbon ? .72 : 1.6) / 16}cqw`, color: colors[p.i % 4] }}>
      {p.candy ? <Candy /> : p.ribbon ? <svg viewBox="0 0 34 28"><path d="M4 4C5 18 29 6 29 18c0 5-5 6-8 6" /></svg> : null}
    </div>)}</div>;
}

export default function ClearOverlay({ session, elapsed = 0, collected, total, startedAt, children }) {
  const seconds = (elapsed % 60).toFixed(1).padStart(4, '0');
  return <div className="pr-overlay pr-clear-overlay">
    <section className="pr-clear-stage" aria-label="클리어 결과">
      <CandyBurst startedAt={startedAt} />
      <div className="pr-clear-level">LEVEL {String(session?.lv ?? '-').padStart(2, '0')} <span>·</span> {session?.name}</div>
      <h1 className="pr-clear-wordmark" aria-label="CLEAR!">
        <svg viewBox="112 80 1970 590" aria-hidden="true"><image href="/assets/ui/clear-wordmark.png" width="2172" height="724" /></svg>
      </h1>
      <p className="pr-clear-caption">펌킨의 할로윈 대작전 성공!</p>
      <div className="pr-clear-footer">
        <div className="pr-clear-stats">
          <div className="pr-clear-candy-stat"><Candy /><div><span>모은 달빛 사탕</span><b>{collected} <small>/ {total}</small></b></div></div>
          <i aria-hidden="true" />
          <div className="pr-clear-time"><span>클리어 기록</span><b>{Math.floor(elapsed / 60)}:{seconds.slice(0, 2)}<small>{seconds.slice(2)}</small></b></div>
        </div>
        {children}
      </div>
    </section>
  </div>;
}
