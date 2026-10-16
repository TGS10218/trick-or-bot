import React, { useLayoutEffect, useRef, useState } from 'react';
import CryingPumpkin from './CryingPumpkin.jsx';
import ReadyCards from './ReadyCards.jsx';
import { READY_CARD_CONTENT } from './readyCardData.js';
import './roundOverlays.css';

function Candy() {
  return <svg viewBox="40 178 560 292" className="pr-round-candy" aria-hidden="true">
    <image href="/assets/ui/top-hud-icons-v1.png" width="1254" height="1254" />
  </svg>;
}

function Wordmark({ start = false }) {
  return <svg viewBox={start ? '185 70 1200 425' : '40 585 1450 365'} aria-hidden="true">
    <image href="/assets/ui/round-wordmarks.png" width="1536" height="1024" />
  </svg>;
}

function StartButton({ onStart }) {
  const [imageFailed, setImageFailed] = useState(false);
  return <button type="button" className={`pr-start pr-start-art${imageFailed ? ' pr-start-art-fallback' : ''}`}
    aria-label="게임 시작 (Enter)" aria-keyshortcuts="Enter"
    onClick={(event) => { event.currentTarget.blur(); onStart(); }}>
    {imageFailed ? <span>게임 시작 (Enter)</span>
      : <img src="/assets/ui/game-start-button.png" width="2172" height="724" alt="" draggable="false"
        onError={() => setImageFailed(true)} />}
  </button>;
}

// Fit real DOM copy, including font substitutions and enlarged text, instead
// of shrinking fonts or clipping a fixed number of lines. Both cards share the
// largest minimum and the row rearranges when its available space is smaller.
function PreparationLayout({ session, readySessionKey, title, guide, onStart }) {
  const layoutRef = useRef(null);
  const headingRef = useRef(null);
  const [fit, setFit] = useState({ minimum: 0, layout: 'row', flow: 'row' });
  useLayoutEffect(() => {
    const layout = layoutRef.current;
    const measure = () => {
      const rootSize = parseFloat(getComputedStyle(document.documentElement).fontSize);
      let minimum = Math.max(19 * rootSize, fit.minimum);
      let copyHeight = 0;
      for (const copy of layout.querySelectorAll('.pr-ready-card-copy')) {
        const content = copy.firstElementChild;
        copyHeight = Math.max(copyHeight, content.offsetHeight);
        const ratio = content.offsetHeight / copy.clientHeight;
        if (ratio > 1.01) minimum = Math.max(minimum, Math.ceil(copy.closest('.pr-ready-card').clientWidth * Math.sqrt(ratio)) + 4);
      }
      const width = layout.parentElement.clientWidth;
      // All arrangements share a screen center and equal horizontal padding.
      const rowAvailable = width - 48;
      const rowHeight = window.innerHeight - 306; // top HUD and bottom guide/status rails
      const preferred = Math.max(540, minimum); // about 1.5 × the previous desktop cards
      const pairMinimum = Math.max(456, minimum);
      const pairFits = rowAvailable >= 2 * pairMinimum + 24;
      const arrangement = rowAvailable >= 2 * preferred + 17 * rootSize + 48 && preferred * 4 / 3 <= rowHeight ? 'row'
        : pairFits ? 'pair' : 'column';
      const mapHeight = 260 * (session.map?.h ?? 1) / (session.map?.w ?? 1);
      const paneTop = Math.max(156 + (headingRef.current?.offsetHeight ?? 0), mapHeight + 32);
      const pageFlow = window.innerHeight <= 700 || (window.innerWidth <= 895 && window.innerHeight <= 780)
        || (window.innerWidth > 895 && window.innerHeight - 150 - paneTop < copyHeight + 48);
      const flow = arrangement === 'row' ? 'row' : pageFlow ? 'page' : window.innerWidth <= 895 ? 'stack' : 'split';
      setFit(previous => previous.minimum === minimum && previous.layout === arrangement && previous.flow === flow
        ? previous : { minimum, layout: arrangement, flow });
    };
    const observer = new ResizeObserver(measure);
    observer.observe(layout.parentElement);
    if (headingRef.current) observer.observe(headingRef.current);
    for (const copy of layout.querySelectorAll('.pr-ready-card-copy')) {
      observer.observe(copy); observer.observe(copy.firstElementChild);
    }
    window.addEventListener('resize', measure);
    measure();
    return () => { observer.disconnect(); window.removeEventListener('resize', measure); };
  }, [fit.minimum, fit.layout]);
  useLayoutEffect(() => {
    // Oversized phone cards start centered; subsequent manual panning is free.
    const content = layoutRef.current.parentElement;
    const centerCards = () => {
      const cards = layoutRef.current.getBoundingClientRect();
      const viewport = content.getBoundingClientRect();
      content.scrollLeft = fit.layout === 'column'
        ? Math.max(0, content.scrollLeft + cards.x + cards.width / 2 - viewport.x - content.clientLeft - content.clientWidth / 2)
        : 0;
    };
    centerCards();
    window.addEventListener('resize', centerCards);
    return () => window.removeEventListener('resize', centerCards);
  }, [fit.minimum, fit.layout, fit.flow]);
  const center = <div className="pr-ready-center">
    {title}
    <div className="pr-round-count"><StartButton onStart={onStart} /></div>
  </div>;
  return <><div className="pr-ready-presentation" data-layout={fit.layout} data-flow={fit.flow}>
    {fit.layout !== 'row' && <div ref={headingRef} className="pr-ready-heading">{center}</div>}
    <div className="pr-ready-scroll" data-layout={fit.layout}>
      <div className="pr-ready-content">
        <div ref={layoutRef} className="pr-ready-layout" data-layout={fit.layout} style={{ '--pr-ready-card-min': `${fit.minimum || 304}px` }}>
          {fit.layout === 'row' && center}
          <ReadyCards key={`${readySessionKey ?? ''}:${session.lv}`} level={session.lv} />
        </div>
        {fit.layout !== 'row' && guide}
      </div>
    </div>
  </div>
    {fit.layout === 'row' && <div className="pr-ready-content pr-ready-instructions">{guide}</div>}
  </>;
}

// onStart: 두 로봇이 준비돼서 시작 버튼을 기다릴 때만 넘어온다 (누르면 3 · 2 · 1)
export function ReadyOverlay({ session, total, count, status, onStart, readySessionKey }) {
  const started = !status && count === 0;
  const title = <div className="pr-round-title"><span>LEVEL {String(session?.lv ?? '-').padStart(2, '0')}</span><b>{session?.name ?? ''}</b></div>;
  const guide = <div className="pr-round-guide">
    <p><Candy /><span>달빛 사탕 <b>{total}개</b>{session?.treatZones?.length
      ? `와 트릿하우스 ${session.treatZones.length}곳을 모두 완료하고 탈출하세요`
      : '를 모아 탈출하세요'}</span></p>
    <div><span><kbd>W</kbd> 전진</span><span><kbd>A</kbd><kbd>D</kbd> 회전</span><i /><span>부우에게 3번 잡히면 끝</span></div>
    <small>게임패드 · 왼쪽 스틱 / 방향키</small>
  </div>;
  // This is the actual start-button branch, not merely game.s === 'ready':
  // connection/robot waiting, spectators and the armed countdown have no cards.
  if (!status && onStart && READY_CARD_CONTENT[session?.lv]) {
    return <div className="pr-overlay pr-round-ready pr-round-preparing"
      style={{ '--pr-ready-map-height': `${Math.round(260 * (session.map?.h ?? 1) / (session.map?.w ?? 1))}px` }}>
      <PreparationLayout key={`${readySessionKey ?? ''}:${session.lv}`} session={session} readySessionKey={readySessionKey} title={title} guide={guide} onStart={onStart} />
    </div>;
  }
  return <div className={`pr-overlay pr-round-ready ${started ? 'started' : ''}`}>
    <div className="pr-round-stage">
      {title}
      <div className="pr-round-count" role="status">
        {status ? <p className="pr-round-wait">{status}</p>
          : onStart ? <StartButton onStart={onStart} />
          : started ? <strong className="pr-round-wordmark start" role="img" aria-label="START!"><Wordmark start /></strong>
            : <strong className="pr-round-number">{count ?? 3}</strong>}
      </div>
      {!status && !onStart && <div className="pr-round-dots" aria-hidden="true">{[3, 2, 1].map((n) => <i key={n} className={count <= n ? 'lit' : ''} />)}</div>}
      {!status && !onStart && <p className="pr-round-caption">{started ? '부우를 피해 사탕을 모으세요!' : '곧 시작해요'}</p>}
      {guide}
    </div>
  </div>;
}

export function GameOverOverlay({ reason, collected, total, watching = false, onLeave }) {
  const title = reason === 'caught' ? '부우에게 잡혔다!' : reason === 'timeout' ? '시간 초과!' : '게임이 종료됐어요';
  const quote = reason === 'caught' ? '부우: “축제 시작 전에는 사탕 금지야!”' : reason === 'timeout' ? '축제의 종이 울렸어요.' : '';
  return <div className="pr-overlay pr-gameover-overlay">
    <section className="pr-round-stage" aria-labelledby="pr-gameover-title">
      <CryingPumpkin />
      <h1 id="pr-gameover-title" className="pr-round-wordmark" aria-label="GAME OVER"><Wordmark /></h1>
      <div className="pr-gameover-copy"><h2>{title}</h2><p>{watching ? '관전 중 · 플레이어가 다음 판을 준비하고 있어요' : quote}</p></div>
      <div className="pr-gameover-score"><Candy /><span>모은 달빛 사탕</span><b>{collected} <small>/ {total}</small></b></div>
      <button type="button" className="pr-gameover-button" onClick={onLeave}>{watching ? '직접 플레이하러 가기' : '레벨 선택으로'}<span aria-hidden="true">→</span></button>
    </section>
  </div>;
}
