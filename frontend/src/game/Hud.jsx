// 플레이 화면 HUD 컴포넌트: 하트·추적·두근두근·CCTV 상태 바, 모래시계·망토 아이템 칸,
// 의심 게이지, 피격·추격 화면 연출. 값은 모두 서버가 준 것을 그린다.

import React, { useEffect, useRef, useState } from 'react';
import { itemIconUrl } from './itemIcon.js';

// 데드 바이 데이라이트(생존자 상태 아이콘·공포 반경 심장박동)와 제5인격(감지 경고·화면 가장자리 연출)을 참고한 HUD.
// 값은 모두 서버가 준다: hud = {hp, max, bs(부우 상태), sg(의심 0~1), cc(CCTV 감지)}, heartbeat = 부우와의 거리로 계산한 0~1

const Heart = ({ full }) => (
  <svg viewBox="0 0 24 22" aria-hidden="true">
    <path d="M12 21s-8.5-5.6-10.6-10.3C-.3 6.6 2.4 2 6.6 2c2.4 0 4 1.3 5.4 3.1C13.4 3.3 15 2 17.4 2c4.2 0 6.9 4.6 5.2 8.7C20.5 15.4 12 21 12 21z"
      fill={full ? 'url(#pr-heart-fill)' : 'none'} stroke={full ? '#ffb3b3' : '#6b4a5a'} strokeWidth="1.6" />
  </svg>
);

const PumpkinFace = () => (
  <svg viewBox="0 0 40 40" aria-hidden="true">
    <path d="M20 9c1-3 3-5 5-5" stroke="#3f6b2a" strokeWidth="3" fill="none" strokeLinecap="round" />
    <ellipse cx="20" cy="23" rx="16" ry="13" fill="url(#pr-pumpkin-fill)" />
    <path d="M14 11c-3 4-3 20 0 24M26 11c3 4 3 20 0 24" stroke="#b4460a" strokeWidth="1.4" fill="none" />
    <path d="M10 19l5-3 2 5zM30 19l-5-3-2 5z" fill="#3a1600" />
    <path d="M11 26q9 7 18 0l-3 2-2-2-2 2-2-2-2 2-2-2-2 2z" fill="#3a1600" />
  </svg>
);

const GhostIcon = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 2a8 8 0 0 0-8 8v12l3-2 2.5 2 2.5-2 2.5 2 2.5-2 3 2V10a8 8 0 0 0-8-8z" fill="currentColor" />
    <circle cx="9" cy="10" r="1.6" fill="#1a0b14" /><circle cx="15" cy="10" r="1.6" fill="#1a0b14" />
  </svg>
);

const PulseIcon = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 21s-8.5-5.6-10.6-10.3C-.3 6.6 2.4 2 6.6 2c2.4 0 4 1.3 5.4 3.1C13.4 3.3 15 2 17.4 2c4.2 0 6.9 4.6 5.2 8.7C20.5 15.4 12 21 12 21z" fill="currentColor" />
    <path d="M3 11h4l2-3 3 6 2-4 1 1h6" stroke="#1a0b14" strokeWidth="1.6" fill="none" strokeLinejoin="round" />
  </svg>
);

const EyeIcon = ({ open }) => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    {open ? (
      <>
        <path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z" fill="currentColor" />
        <circle cx="12" cy="12" r="4" fill="#1a0b14" /><circle cx="12" cy="12" r="1.8" fill="#ff4d4d" />
      </>
    ) : (
      <path d="M2 10q10 9 20 0M5 13l-2 3M9 15l-1 3M15 15l1 3M19 13l2 3" stroke="currentColor" strokeWidth="1.8" fill="none" strokeLinecap="round" />
    )}
  </svg>
);

// 먹어 둔 아이템 칸 종류: 키(1·2)와 문구. 칸 두 개는 항상 이 순서·자리에 있다 (왼쪽부터 모래시계 1, 투명망토 2)
const ITEM_SLOTS = {
  hourglass: { label: '모래시계', key: 1, fallback: '⌛', ready: '모래시계: 1 키로 사용', active: '모래시계 사용 중: 타이머와 부우 정지' },
  cloak: { label: '투명망토', key: 2, fallback: '🧥', ready: '투명망토: 2 키로 사용', active: '투명망토 사용 중: 부우에게 들키지 않음' },
};
const NO_ITEM = { held: 0, active: false, remaining: 0 };

// 맵 위의 3D 아이템을 그대로 찍은 이미지 (itemIcon.js). WebGL을 못 쓰면 글자 아이콘
const ItemIcon = ({ kind }) => {
  const [src] = useState(() => itemIconUrl(kind));
  return src ? <img className="pr-item-img" src={src} alt="" draggable="false" /> : <span className="pr-item-fallback" aria-hidden="true">{ITEM_SLOTS[kind].fallback}</span>;
};

// 항상 보이는 칸. 아직 못 먹었으면 흐린 빈 칸(empty), 가지고 있으면 밝게(ready, 키 안내), 효과 중에는 남은 초(active)
const ItemSlot = ({ kind, held, active, remaining }) => {
  const slot = ITEM_SLOTS[kind];
  const state = active ? 'active' : held > 0 ? 'ready' : 'empty';
  return (
    <div className={`pr-item-slot ${kind} ${state}`}
      title={{ active: slot.active, ready: slot.ready, empty: `${slot.label}: 아직 없음 (먹으면 ${slot.key} 키로 사용)` }[state]}>
      <ItemIcon kind={kind} />
      <small>{active ? `${Math.ceil(remaining)}초` : slot.label}</small>
      {!active && <kbd className="pr-item-key">{slot.key}</kbd>}
      {held > 1 && <b className="pr-item-count">×{held}</b>}
    </div>
  );
};

// SVG 그라데이션 정의 (한 번만)
export const HudDefs = () => (
  <svg width="0" height="0" style={{ position: 'absolute' }} aria-hidden="true">
    <defs>
      <linearGradient id="pr-heart-fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#ff6b6b" /><stop offset="1" stopColor="#b3122e" /></linearGradient>
      <radialGradient id="pr-pumpkin-fill" cx=".35" cy=".35" r=".8"><stop offset="0" stopColor="#ffc46b" /><stop offset=".6" stopColor="#ff7a00" /><stop offset="1" stopColor="#a63c00" /></radialGradient>
    </defs>
  </svg>
);

// ---- 왼쪽 하단 상태 바: 초상화 + 하트 + 추적 / 두근두근 / CCTV, 그 오른쪽에 먹어 둔 모래시계·투명망토 칸 ----
// items = {hourglass, cloak}, 각각 {held: 먹고 아직 안 쓴 개수, active: 효과 중, remaining: 효과 남은 초}. 모두 서버가 준 값이다
export function StatusBar({ hud, heartbeat, showCctv, items = {} }) {
  const hpRatio = hud.max ? hud.hp / hud.max : 1;
  const chase = hud.bs === 'chase';
  const search = hud.bs === 'search';
  const ring = chase ? 'chase' : hpRatio <= 1 / 3 ? 'low' : hpRatio < 1 ? 'hurt' : 'ok';

  // 하트가 줄어든 순간 해당 칸에 깨지는 연출
  const prevHp = useRef(hud.hp);
  const [lost, setLost] = useState(null);
  useEffect(() => {
    if (hud.hp < prevHp.current) {
      setLost(hud.hp);
      const t = setTimeout(() => setLost(null), 900);
      prevHp.current = hud.hp;
      return () => clearTimeout(t);
    }
    prevHp.current = hud.hp;
    return undefined;
  }, [hud.hp]);

  useEffect(() => { for (const kind of Object.keys(ITEM_SLOTS)) itemIconUrl(kind); }, []);  // 먹는 순간에 멈칫하지 않게 미리 만들어 둔다

  const beatSec = heartbeat > 0 ? 60 / (70 + 90 * heartbeat) : 1;

  return (
    <div className="pr-bottom-left">
    <div className="pr-status-bar">
      <div className={`pr-portrait ring-${ring}`}><PumpkinFace /></div>
      <div className="pr-status-right">
        <div className="pr-hearts">
          {Array.from({ length: hud.max }, (_, i) => (
            <span key={i} className={`pr-heart ${i < hud.hp ? 'full' : 'empty'} ${lost === i ? 'lost' : ''}`}><Heart full={i < hud.hp} /></span>
          ))}
        </div>
        <div className="pr-status-icons">
          <div className={`pr-tile chase ${chase ? 'on' : search ? 'warn' : ''}`} title="추적 여부">
            <GhostIcon /><small>{chase ? '추적 중' : search ? '수색 중' : '추적'}</small>
          </div>
          <div className={`pr-tile beat ${heartbeat > 0 ? 'on' : ''}`} title="두근두근: 부우가 가까이 있음"
            style={{ '--beat': `${beatSec}s`, '--beat-scale': 1.08 + 0.25 * heartbeat }}>
            <PulseIcon /><small>{heartbeat > 0 ? '두근두근' : '조용함'}</small>
          </div>
          {showCctv && (
            <div className={`pr-tile cctv ${hud.cc ? 'on' : ''}`} title="CCTV 감지">
              <EyeIcon open={!!hud.cc} /><small>{hud.cc ? '들켰다!' : 'CCTV'}</small>
            </div>
          )}
        </div>
      </div>
    </div>
    {Object.keys(ITEM_SLOTS).map((kind) => <ItemSlot key={kind} kind={kind} {...(items[kind] ?? NO_ITEM)} />)}
    </div>
  );
}

// ---- 중앙 하단 의심 게이지: 0이면 숨김, 차오를수록 ? → ! ----
export function SuspicionGauge({ sg, chase }) {
  const v = chase ? 1 : sg;
  const full = v >= 1;
  const level = v >= 0.66 ? 'high' : v >= 0.33 ? 'mid' : 'low';
  return (
    <div className={`pr-gauge ${v > 0 ? 'show' : ''} ${level} ${full ? 'full' : ''}`} style={{ '--sg': v }}>
      <div className="pr-gauge-icon">{full ? '!' : '?'}</div>
      <div className="pr-gauge-body">
        <div className="pr-gauge-label">{chase ? '부우가 쫓아온다!' : full ? '발각!' : '부우가 수상하게 여긴다'}</div>
        <div className="pr-gauge-track">
          <i className="pr-gauge-fill" />
          <span className="pr-gauge-tick" style={{ left: '33%' }} /><span className="pr-gauge-tick" style={{ left: '66%' }} />
        </div>
      </div>
    </div>
  );
}

// ---- 화면 연출: 공포 반경 맥박, 추적 중 흐림·붉어짐, 피격 BOO!! ----
export function ScreenEffects({ heartbeat, chase, hit }) {
  const [boo, setBoo] = useState(null);
  useEffect(() => {
    if (!hit) return undefined;
    setBoo(hit.n);
    const t = setTimeout(() => setBoo(null), 1300);
    return () => clearTimeout(t);
  }, [hit?.n]);

  const beatSec = heartbeat > 0 ? 60 / (70 + 90 * heartbeat) : 1;
  return (
    <>
      {heartbeat > 0 && (
        <div className="pr-fx-beat" style={{ '--beat': `${beatSec}s`, '--beat-k': 0.25 + 0.65 * heartbeat }} />
      )}
      {chase && <div className="pr-fx-chase" />}
      {boo != null && (
        <div key={boo} className="pr-fx-hit"><span>BOO!!</span></div>
      )}
    </>
  );
}
