import React, { useEffect, useState } from 'react';
import { READY_CARD_CONTENT, READY_CARD_FRAMES } from './readyCardData.js';
import { READY_CARD_TIMING, scheduleReadyCardReveal } from './readyCardReveal.js';
import './readyCards.css';

const reduceMotionQuery = '(prefers-reduced-motion: reduce)';
const motionPreference = () => typeof window !== 'undefined' && window.matchMedia?.(reduceMotionQuery).matches;
const areaStyle = ({ x, y, width, height }) => ({ left: `${100 * x}%`, top: `${100 * y}%`, width: `${100 * width}%`, height: `${100 * height}%` });
const alignmentStyle = ({ scale, y }) => ({ transform: `translateY(${100 * y}%) scale(${scale})` });

function CardImage({ src, alt = '', className = '', style, onFailure }) {
  const [failed, setFailed] = useState(false);
  if (failed) return null;
  return <img src={src} alt={alt} className={className} style={style} draggable="false"
    onError={() => { setFailed(true); onFailure?.(); }} />;
}

function KeyText({ children }) {
  return children.split(/(\[1\])/g).map((part, index) => part === '[1]'
    ? <kbd key={index}>1</kbd> : <React.Fragment key={index}>{part}</React.Fragment>);
}

function ReadyCard({ content, phase }) {
  const frame = READY_CARD_FRAMES[content.side];
  const [missingFrame, setMissingFrame] = useState(false);
  const revealed = phase === 'front';
  return <article className={`pr-ready-card pr-ready-card--${content.side}`} data-side={content.side} data-level={content.level} data-phase={phase}
    style={{ '--pr-card-flip-duration': `${READY_CARD_TIMING.flipDuration}ms` }}>
    <div className="pr-ready-card-rotor">
      <div className="pr-ready-card-face pr-ready-card-back" aria-hidden="true">
        <div className="pr-ready-card-artboard" style={alignmentStyle(frame.backAlignment)}>
          <CardImage key={frame.backSrc} src={frame.backSrc} className="pr-ready-card-frame" />
        </div>
      </div>
      <div className="pr-ready-card-face pr-ready-card-front" aria-hidden={!revealed}>
        <div className="pr-ready-card-artboard" style={alignmentStyle(frame.frontAlignment)}>
          <CardImage key={frame.frontFrameSrc} src={frame.frontFrameSrc} className="pr-ready-card-frame" onFailure={() => setMissingFrame(true)} />
          <div className={`pr-ready-card-illustration pr-ready-card-effect--${content.effect}`} style={areaStyle(frame.illustrationArea)}>
            <CardImage key={content.illustrationSrc} src={content.illustrationSrc} alt={content.illustrationAlt}
              style={{ objectPosition: content.illustrationPosition }} />
            <span className="pr-ready-card-sparkles" aria-hidden="true">✦<i>✧</i></span>
          </div>
          <div className="pr-ready-card-copy" style={areaStyle(frame.textArea)}>
            <div>
              {missingFrame && <small className="pr-ready-card-missing">카드 프레임을 불러오지 못했어요.</small>}
              <h2>{content.title}</h2>
              <p><KeyText>{content.body}</KeyText></p>
              {content.note && <small>{content.note}</small>}
            </div>
          </div>
        </div>
      </div>
    </div>
  </article>;
}

// Parent keys this pair by stable round + level, and mounts it ONLY while the
// real preparation start button is visible. Position/network/image updates
// therefore cannot reset a reveal. Unmount is immediate at countdown entry.
export default function ReadyCards({ level }) {
  const [phases, setPhases] = useState(() => {
    const phase = motionPreference() ? 'front' : 'back';
    return { left: phase, right: phase };
  });
  useEffect(() => {
    const media = window.matchMedia?.(reduceMotionQuery);
    const stop = media?.matches ? () => {} : scheduleReadyCardReveal((side, phase) => setPhases(previous => ({ ...previous, [side]: phase })));
    const onChange = () => {
      if (!media.matches) return; // Already revealed cards stay open for this entry.
      stop(); setPhases({ left: 'front', right: 'front' });
    };
    media?.addEventListener('change', onChange);
    return () => { stop(); media?.removeEventListener('change', onChange); };
  }, []);
  return (READY_CARD_CONTENT[level] ?? []).map(content => <ReadyCard key={content.id} content={content} phase={phases[content.side]} />);
}
