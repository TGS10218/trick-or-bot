import React, { useId } from 'react';
import './topHud.css';

const ATLAS = '/assets/ui/top-hud-icons-v1.png';
// Insets select the four transparent sprites without changing their shared artwork.
const ICON_BOUNDS = {
  candy: ['40 178 560 292', '667 178 560 292'],
  house: ['40 675 570 495', '667 675 570 495'],
};

function ObjectiveIcon({ kind, complete }) {
  return (
    <svg className={`pr-top-icon ${kind} ${complete ? 'complete' : 'incomplete'}`}
      viewBox={ICON_BOUNDS[kind][complete ? 0 : 1]} aria-hidden="true" focusable="false">
      <image href={ATLAS} width="1254" height="1254" />
    </svg>
  );
}

function TopFrame() {
  const id = useId();
  const outline = 'M30 48H252C270 48 269 4 294 4H426C451 4 450 48 468 48H690Q716 48 716 74V114Q716 140 690 140H30Q4 140 4 114V74Q4 48 30 48Z';
  return (
    <svg className="pr-top-frame" viewBox="0 0 720 144" preserveAspectRatio="none" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={`${id}-face`} x2="0" y2="1">
          <stop stopColor="#35203e" /><stop offset=".46" stopColor="#281730" /><stop offset="1" stopColor="#1b1024" />
        </linearGradient>
        <linearGradient id={`${id}-rim`} x2="0" y2="1">
          <stop stopColor="#91709f" /><stop offset=".5" stopColor="#5e3f6e" /><stop offset="1" stopColor="#463051" />
        </linearGradient>
        <linearGradient id={`${id}-accent`} x2="0" y2="1">
          <stop className="pr-top-accent-light" /><stop offset="1" className="pr-top-accent-dark" />
        </linearGradient>
      </defs>
      <path d={outline} fill={`url(#${id}-face)`} stroke={`url(#${id}-rim)`} strokeWidth="6" />
      <path d={outline} fill="none" stroke="#b394c5" strokeOpacity=".22" strokeWidth="1" />
      <path d="M277 14Q283 4 294 4H426Q437 4 443 14" fill="none"
        stroke={`url(#${id}-accent)`} strokeWidth="4" strokeLinecap="round" />
    </svg>
  );
}

// Presentation only: collection/completion and time remain owned by GameEngine.
export default function TopHud({ timerText, warn, candies, collected, treatZones, treats,
  view, onViewChange, minimapHeight, children }) {
  const candyLabel = `사탕 ${collected.size}/${candies.length}개 수집`;
  const houseLabel = `트릿하우스 ${treats.size}/${treatZones.length}곳 완료`;
  return (
    <div className={`pr-top${warn ? ' warn' : ''}`} style={{ '--pr-top-below-map': `${minimapHeight + 28}px` }}>
      <div className="pr-top-panel">
        <TopFrame />
        <div className="pr-top-time" role="timer" aria-label={`남은 시간 ${timerText}`}>{timerText}</div>
        <div className="pr-top-content">
          <div className="pr-top-candies" role="img" aria-label={candyLabel} title={candyLabel}>
            {candies.map(candy => <ObjectiveIcon key={candy.id} kind="candy" complete={collected.has(candy.id)} />)}
          </div>
          <div className="pr-top-right">
            {treatZones.length > 0 && (
              <div className="pr-top-houses" role="img" aria-label={houseLabel} title={houseLabel}>
                {treatZones.map(zone => <ObjectiveIcon key={zone.id} kind="house" complete={treats.has(zone.id)} />)}
              </div>
            )}
            <button type="button" className="pr-top-view" onClick={onViewChange}
              title="V 키로도 바꿀 수 있어요" aria-label={`현재 ${view === 'camera' ? '카메라' : '쿼터뷰'}, 보기 전환 (V)`}>
              <span>{view === 'camera' ? '카메라' : '쿼터뷰'}</span><kbd>V</kbd>
            </button>
          </div>
        </div>
      </div>
      <div className="pr-top-notices">{children}</div>
    </div>
  );
}
