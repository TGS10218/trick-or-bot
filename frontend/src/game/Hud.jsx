// 플레이 화면 HUD 컴포넌트: 하트·추적·두근두근·CCTV 상태 바, 모래시계·망토 아이템 칸,
// 의심 게이지, 피격·추격 화면 연출. 값은 모두 서버가 준 것을 그린다.

import React, { useEffect, useRef, useState } from 'react';
import { itemIconUrl } from './itemIcon.js';

// 데드 바이 데이라이트(생존자 상태 아이콘·공포 반경 심장박동)와 제5인격(감지 경고·화면 가장자리 연출)을 참고한 HUD.
// 값은 모두 서버가 준다: hud = {hp, max, bs(부우 상태), sg(의심 0~1), cc(CCTV 감지)}, heartbeat = 부우와의 거리로 계산한 0~1

const Heart = ({ full }) => (
  <svg viewBox="0 0 24 22" aria-hidden="true">
    <path d="M12 21s-8.5-5.6-10.6-10.3C-.3 6.6 2.4 2 6.6 2c2.4 0 4 1.3 5.4 3.1C13.4 3.3 15 2 17.4 2c4.2 0 6.9 4.6 5.2 8.7C20.5 15.4 12 21 12 21z"
      fill={full ? 'url(#pr-heart-fill)' : '#170c1e'} stroke={full ? '#ffb3b3' : '#b996c6'} strokeWidth="1.8" />
  </svg>
);

// 초상: 3D 펌킨 모델을 애니메이션마다 한 번씩 찍어 둔 그림. 맵 위 펌킨이 하는 애니메이션과 같은 표정을 보여 준다
const PUMPKIN_FACES = {
  IDLE: '/assets/ui/pumpkin_face_idle.webp',
  WALK: '/assets/ui/pumpkin_face_idle.webp',  // 걷기는 평소 얼굴
  CANDY_COLLECTED: '/assets/ui/pumpkin_face_candy_collected.webp',
  ITEM_COLLECTED: '/assets/ui/pumpkin_face_item_collected.webp',
  HIT: '/assets/ui/pumpkin_face_hit.webp',
  CLEARED: '/assets/ui/pumpkin_face_cleared.webp',
  FAILED: '/assets/ui/pumpkin_face_failed.webp',
};

// CCTV에 들켰을 때 뜨는 금빛 쌍안경 (맵의 파수꾼들이 든 쌍안경). 렌즈가 빨갛게 번쩍인다 (pr-lens-flash)
const Binoculars = () => (
  <svg viewBox="0 0 160 110" aria-hidden="true">
    <defs>
      <radialGradient id="pr-bino-lens" cx=".35" cy=".35" r=".8"><stop offset="0" stopColor="#9fd3ff" /><stop offset=".6" stopColor="#2b3d7a" /><stop offset="1" stopColor="#151a3a" /></radialGradient>
      <radialGradient id="pr-bino-red" cx=".4" cy=".4" r=".8"><stop offset="0" stopColor="#fff0f0" /><stop offset=".35" stopColor="#ff5f6d" /><stop offset="1" stopColor="#8a0020" /></radialGradient>
      <linearGradient id="pr-bino-gold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#ffe08a" /><stop offset="1" stopColor="#c8902c" /></linearGradient>
    </defs>
    <rect x="66" y="40" width="28" height="24" rx="8" fill="url(#pr-bino-gold)" stroke="#5a3a10" strokeWidth="3" />
    <circle cx="45" cy="62" r="33" fill="url(#pr-bino-gold)" stroke="#5a3a10" strokeWidth="4" />
    <circle cx="115" cy="62" r="33" fill="url(#pr-bino-gold)" stroke="#5a3a10" strokeWidth="4" />
    <circle cx="45" cy="62" r="22" fill="url(#pr-bino-lens)" stroke="#3a2608" strokeWidth="3" />
    <circle cx="115" cy="62" r="22" fill="url(#pr-bino-lens)" stroke="#3a2608" strokeWidth="3" />
    <circle className="pr-lens-flash" cx="45" cy="62" r="20" fill="url(#pr-bino-red)" />
    <circle className="pr-lens-flash" cx="115" cy="62" r="20" fill="url(#pr-bino-red)" />
    <circle cx="37" cy="53" r="6" fill="#fff" opacity=".9" /><circle cx="107" cy="53" r="6" fill="#fff" opacity=".9" />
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
    </defs>
  </svg>
);

// ---- 왼쪽 하단 상태 바: 초상화 + 하트, 그 오른쪽에 먹어 둔 모래시계·투명망토 칸 ----
// 추적은 가운데 의심 게이지, CCTV는 상단 바 아래 쌍안경(CctvAlert)이 보여 주고, 두근두근은 초상 테두리가 박동에 맞춰 뛴다
// items = {hourglass, cloak}, 각각 {held: 먹고 아직 안 쓴 개수, active: 효과 중, remaining: 효과 남은 초}. 모두 서버가 준 값이다
// itemKinds = 이 레벨에 놓인 아이템 종류. 여기에 있는 종류만 칸을 보여 준다 (없는 아이템 칸으로 헷갈리지 않게)
// pumpkinClip = 3D 펌킨이 지금 하는 애니메이션 이름 (초상 표정)
export function StatusBar({ hud, heartbeat, items = {}, itemKinds = [], pumpkinClip = 'IDLE' }) {
  const hpRatio = hud.max ? hud.hp / hud.max : 1;
  const chase = hud.bs === 'chase';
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
  useEffect(() => { for (const url of Object.values(PUMPKIN_FACES)) new Image().src = url; }, []);  // 표정이 바뀌는 순간 늦게 뜨지 않게

  const beatSec = heartbeat > 0 ? 60 / (70 + 90 * heartbeat) : 1;

  return (
    <div className="pr-bottom-left">
      <div className="pr-status-bar">
        <div className={`pr-portrait ring-${ring} ${heartbeat > 0 ? 'beat' : ''}`}
          style={{ '--beat': `${beatSec}s`, '--beat-scale': 1.05 + 0.1 * heartbeat }}>
          <img src={PUMPKIN_FACES[pumpkinClip] ?? PUMPKIN_FACES.IDLE} alt="" draggable="false" />
        </div>
        <div className="pr-hearts">
          {Array.from({ length: hud.max }, (_, i) => (
            <span key={i} className={`pr-heart ${i < hud.hp ? 'full' : 'empty'} ${lost === i ? 'lost' : ''}`}><Heart full={i < hud.hp} /></span>
          ))}
        </div>
      </div>
      {Object.keys(ITEM_SLOTS).filter((kind) => itemKinds.includes(kind)).map((kind) => <ItemSlot key={kind} kind={kind} {...(items[kind] ?? NO_ITEM)} />)}
    </div>
  );
}

// ---- 상단 바 아래 CCTV 경고: 들킨 동안에만 쌍안경이 튀어나오고 렌즈가 빨갛게 번쩍인다 (평소엔 아무것도 없다) ----
// 들킨 동안은 화면 가장자리도 붉게 물들어 곁눈으로도 알 수 있다
export function CctvAlert({ on }) {
  if (!on) return null;
  return (
    <div className="pr-cctv-alert" role="status">
      <Binoculars /><small>들켰다!</small>
    </div>
  );
}

// 들킨 동안 화면 전체 가장자리를 붉게 (상단 바 안이 아니라 화면에 깔아야 해서 CctvAlert와 따로 둔다)
export function CctvEdge({ on }) {
  return on ? <div className="pr-cctv-edge" /> : null;
}

// ---- 중앙 하단 의심 게이지: 0이면 숨김. 바가 차오르고 부우 얼굴이 채움 끝을 따라온다 (추적 중은 보라로 꽉 참) ----
export function SuspicionGauge({ sg, chase }) {
  const v = chase ? 1 : sg;
  const level = v >= 0.66 ? 'high' : v >= 0.33 ? 'mid' : 'low';
  return (
    <div className={`pr-gauge ${v > 0 ? 'show' : ''} ${chase ? 'chase' : level}`} style={{ '--sg': v }}>
      <div className="pr-gauge-label">{chase ? '부우가 쫓아온다!' : '부우가 수상하게 여긴다'}</div>
      <div className="pr-gauge-track">
        <i className="pr-gauge-fill" />
        <img className="pr-gauge-boo" src={HIT_BOO_URL} alt="" draggable="false" />
      </div>
    </div>
  );
}

// 피격 연출 그림 (부우 + "BOO!" 말풍선)
const HIT_BOO_URL = '/assets/ui/boo_hit.webp';
const HIT_BUBBLE_URL = '/assets/ui/boo_bubble.webp';

// ---- 화면 연출: 공포 반경 맥박, 추적 중 흐림·붉어짐, 피격 BOO! ----
// 피격: 부우가 오른쪽 아래에서 비스듬히 튀어나오고, 왼쪽 위에 "BOO!" 말풍선이 뜬다.
//   가운데(우는 펌킨)는 가리지 않는다
export function ScreenEffects({ heartbeat, chase, hit }) {
  const [boo, setBoo] = useState(null);
  // 처음 잡혔을 때 그림이 늦게 뜨지 않게 미리 불러 둔다
  useEffect(() => {
    new Image().src = HIT_BOO_URL;
    new Image().src = HIT_BUBBLE_URL;
  }, []);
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
        <div key={boo} className="pr-fx-hit">
          <img className="pr-hit-bubble" src={HIT_BUBBLE_URL} alt="BOO!" draggable="false" />
          <img className="pr-hit-boo" src={HIT_BOO_URL} alt="" draggable="false" />
        </div>
      )}
    </>
  );
}
