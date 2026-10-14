import React from 'react';
import CryingPumpkin from './CryingPumpkin.jsx';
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

// onStart: 두 로봇이 준비돼서 시작 버튼을 기다릴 때만 넘어온다 (누르면 3 · 2 · 1)
export function ReadyOverlay({ session, total, count, status, onStart }) {
  const started = !status && count === 0;
  return <div className={`pr-overlay pr-round-ready ${started ? 'started' : ''}`}>
    <div className="pr-round-stage">
      <div className="pr-round-title"><span>LEVEL {String(session?.lv ?? '-').padStart(2, '0')}</span><b>{session?.name ?? ''}</b></div>
      <div className="pr-round-count" role="status">
        {status ? <p className="pr-round-wait">{status}</p>
          : onStart ? <button type="button" className="pr-button pr-start" onClick={(e) => { e.currentTarget.blur(); onStart(); }}>게임 시작 (Enter)</button>
          : started ? <strong className="pr-round-wordmark start" role="img" aria-label="START!"><Wordmark start /></strong>
            : <strong className="pr-round-number">{count ?? 3}</strong>}
      </div>
      {!status && !onStart && <div className="pr-round-dots" aria-hidden="true">{[3, 2, 1].map((n) => <i key={n} className={count <= n ? 'lit' : ''} />)}</div>}
      {!status && !onStart && <p className="pr-round-caption">{started ? '부우를 피해 사탕을 모으세요!' : '곧 시작해요'}</p>}
      <div className="pr-round-guide">
        <p><Candy /><span>달빛 사탕 <b>{total}개</b>{session?.treatZones?.length
          ? `와 트릿하우스 ${session.treatZones.length}곳을 모두 완료하고 탈출하세요`
          : '를 모아 탈출하세요'}</span></p>
        <div><span><kbd>W</kbd>{!session?.mock && <kbd>S</kbd>} {session?.mock ? '전진' : '전진·후진'}</span><span><kbd>A</kbd><kbd>D</kbd> 회전</span><i /><span>부우에게 3번 잡히면 끝</span></div>
        <small>게임패드 · 왼쪽 스틱 / 방향키</small>
      </div>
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
