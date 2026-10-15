// 리플레이 재생 화면: 리더보드에서 고른 판을 지도 위에서 다시 본다.
// 지도 위 펌킨 이동·지나온 길, 타임라인(부우 상태 구간 + 사건 점), 의심 게이지 그래프, 재생·배속·건너뛰기, 사건 효과음.
// 재생 상태기계는 game/replayEngine.js, 표시용 순수 도우미는 game/replayView.js에 있다.
// 부우 위치·길은 지도 정렬 확인 전이라 기본으로 숨기고(BOO_ON_MAP), 버튼으로 켜서 볼 수 있다.

import React, { useCallback, useEffect, useRef, useState } from 'react';
import './replay.css';
import Panel from '../components/Panel.jsx';
import { playSfx, stopGameSounds } from '../game/audio.js';
import { COLORS, itemPosition, prepareMap } from '../game/replayCanvas.js';
import { createReplayEngine, DEFAULT_SPEED, SPEEDS } from '../game/replayEngine.js';
import {
  BOO_ON_MAP, BOO_TRAIL_COLOR, booStateInfo, EVENT_INFO, eventLabel, eventSound, formatTime, gaugePoints, ratioToTime,
  replayErrorMessage,
} from '../game/replayView.js';

const UI_PERIOD_MS = 100;   // 글자·타임라인은 0.1초마다 갱신하고, 지도는 매 프레임 그린다
const SEEK_STEP_MS = 5000;  // 방향키로 건너뛰는 시간

// ---- 불러오기: 리플레이 본문과 그 레벨의 지도 ----
export default function ReplayPage({ target, onBack }) {
  const [loaded, setLoaded] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch(`/api/replays/${target.id}`);
        if (!res.ok) throw new Error(replayErrorMessage(res.status));
        const doc = await res.json();
        const sres = await fetch(`/api/session?lv=${doc.meta.level}`);   // 리플레이가 찍힌 레벨의 지도
        if (!sres.ok) throw new Error('지도를 불러오지 못했습니다.');
        const session = await sres.json();
        const engine = createReplayEngine(doc, { booOnMap: true });        // 보일지는 화면의 버튼이 정한다
        engine.setSpeed(DEFAULT_SPEED);
        if (!cancelled) setLoaded({ doc, session, engine });
      } catch (e) {
        if (!cancelled) setError(e instanceof TypeError ? '리플레이 형식이 올바르지 않습니다.' : e.message);
      }
    })();
    return () => { cancelled = true; };
  }, [target.id]);

  if (error) return <Shell onBack={onBack}><p className="muted" role="alert">{error}</p></Shell>;
  if (!loaded) return <Shell onBack={onBack}><p className="muted">리플레이를 불러오는 중…</p></Shell>;
  return <ReplayPlayer key={target.id} target={target} {...loaded} onBack={onBack} />;
}

function Shell({ children, onBack }) {
  return (
    <main className="page replay">
      <Panel title="REPLAY" className="replay-panel">
        {children}
        <div className="home-action-row"><span />
          <button type="button" className="primary-button" onClick={onBack}>← 리더보드로</button>
        </div>
      </Panel>
    </main>
  );
}

// ---- 지도에 그리기 ----
function prepare(session, doc) {
  const { map, scale, px, meters, base } = prepareMap(session);
  const g = base.getContext('2d');
  // 펌킨이 지나간 길 전체를 흐리게 (지나온 부분은 매 프레임 진하게 덧그린다). 위치 없음 구간은 점선
  const gapKeys = new Set((doc.gaps?.pumpkin ?? []).map(gap => `${gap[0]}-${gap[1]}`));
  const path = doc.tracks.pumpkin.map(point => ({ t: point[0], xy: px(point[1], point[2]) }));
  const stroke = (upTo, color) => {
    g.strokeStyle = color; g.lineWidth = 2; g.lineJoin = 'round';
    for (let i = 1; i < path.length && path[i].t <= upTo; i++) {
      g.setLineDash(gapKeys.has(`${path[i - 1].t}-${path[i].t}`) ? [3, 4] : []);
      g.beginPath(); g.moveTo(...path[i - 1].xy); g.lineTo(...path[i].xy); g.stroke();
    }
    g.setLineDash([]);
  };
  stroke(Infinity, COLORS.trailOld);
  // 부우 길: 하늘색 단색 선(BOO_TRAIL_COLOR), 위치 없음 구간은 점선. 전체를 흐리게 미리 그려 두고(booLayer), 지나온 부분만 매 프레임 덧그린다
  const booPath = (doc.tracks.boo ?? []).map(point => ({ t: point[0], xy: px(point[1], point[2]) }));
  const booGapKeys = new Set((doc.gaps?.boo ?? []).map(gap => `${gap[0]}-${gap[1]}`));
  const strokeBoo = (target, upTo, alpha) => {
    target.strokeStyle = BOO_TRAIL_COLOR; target.lineWidth = 2.5; target.lineJoin = 'round'; target.globalAlpha = alpha;
    for (let i = 1; i < booPath.length && booPath[i].t <= upTo; i++) {
      target.setLineDash(booGapKeys.has(`${booPath[i - 1].t}-${booPath[i].t}`) ? [2, 4] : []);
      target.beginPath(); target.moveTo(...booPath[i - 1].xy); target.lineTo(...booPath[i].xy); target.stroke();
    }
    target.setLineDash([]); target.globalAlpha = 1;
  };
  const booLayer = document.createElement('canvas');
  booLayer.width = base.width; booLayer.height = base.height;
  strokeBoo(booLayer.getContext('2d'), Infinity, 0.35);
  return { map, scale, px, meters, base, path, gapKeys, booLayer, strokeBoo };
}

function draw(canvas, view, session, snap, showBoo) {
  const { px, meters, base, path, gapKeys, booLayer, strokeBoo } = view;
  const g = canvas.getContext('2d');
  g.drawImage(base, 0, 0);
  // 지나온 길 (진하게)
  g.strokeStyle = COLORS.trail; g.lineWidth = 2; g.lineJoin = 'round';
  for (let i = 1; i < path.length && path[i].t <= snap.t; i++) {
    g.setLineDash(gapKeys.has(`${path[i - 1].t}-${path[i].t}`) ? [3, 4] : []);
    g.beginPath(); g.moveTo(...path[i - 1].xy); g.lineTo(...path[i].xy); g.stroke();
  }
  g.setLineDash([]);
  if (showBoo) { g.drawImage(booLayer, 0, 0); strokeBoo(g, snap.t, 1); }        // 부우 길 (전체는 흐리게, 지나온 부분은 진하게)
  // 탈출문·트릿존·아이템·사탕
  const gate = session.gate;
  g.strokeStyle = COLORS.gate; g.lineWidth = 2; g.beginPath();
  g.arc(...px(gate.x, gate.y), meters(gate.zoneR ?? 0.3), 0, Math.PI * 2); g.stroke();
  g.font = '16px sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText('🚪', ...px(gate.x, gate.y));
  for (const zone of session.treatZones ?? []) {
    const done = snap.progress.treats.includes(zone.id);
    g.beginPath(); g.arc(...px(zone.x, zone.y), meters(zone.r), 0, Math.PI * 2);
    g.fillStyle = done ? 'rgba(127,217,107,0.35)' : 'rgba(127,217,107,0.08)'; g.fill();
    g.strokeStyle = COLORS.zone; g.lineWidth = 2; g.stroke();
    if (done) g.fillText('✔', ...px(zone.x, zone.y));
  }
  for (const item of session.items ?? []) {
    if (snap.progress.items.includes(item.id)) continue;
    const { x, y } = itemPosition(item);
    if (Number.isFinite(x)) g.fillText(item.kind === 'cloak' ? '🧥' : '⏳', ...px(x, y));
  }
  for (const candy of session.candies ?? []) {
    const taken = snap.progress.candies.includes(candy.id);
    g.beginPath(); g.arc(...px(candy.x, candy.y), taken ? 4 : 6, 0, Math.PI * 2);
    if (taken) { g.strokeStyle = 'rgba(255,211,106,0.45)'; g.lineWidth = 1.5; g.stroke(); }
    else { g.fillStyle = COLORS.candy; g.fill(); }
  }
  // 부우 (지도 정렬을 확인하기 전이라 버튼을 켰을 때만 그린다)
  if (showBoo && snap.boo) {
    const [bx, by] = px(snap.boo.x, snap.boo.y);
    g.beginPath(); g.arc(bx, by, meters(0.2), 0, Math.PI * 2); g.fillStyle = booStateInfo(snap.bs).color; g.fill();
  }
  // 펌킨: 위치가 끊긴 동안은 마지막 위치에서 점선 고리, 망토 중에는 반투명
  if (snap.pumpkin) {
    const [x, y] = px(snap.pumpkin.x, snap.pumpkin.y);
    const r = Math.max(7, meters(0.17));
    g.save();
    g.globalAlpha = snap.cloaked ? 0.45 : snap.gap.pumpkin ? 0.7 : 1;
    g.beginPath(); g.arc(x, y, r, 0, Math.PI * 2); g.fillStyle = '#ff8a2a'; g.fill();
    g.strokeStyle = '#fff3e0'; g.lineWidth = 2; g.stroke();
    g.beginPath();                                                    // 진행 방향 (map의 y가 위쪽이라 화면 y는 반대)
    g.moveTo(x + Math.cos(-snap.pumpkin.yaw) * (r + 5), y + Math.sin(-snap.pumpkin.yaw) * (r + 5));
    g.lineTo(x + Math.cos(-snap.pumpkin.yaw + 2.5) * r, y + Math.sin(-snap.pumpkin.yaw + 2.5) * r);
    g.lineTo(x + Math.cos(-snap.pumpkin.yaw - 2.5) * r, y + Math.sin(-snap.pumpkin.yaw - 2.5) * r);
    g.closePath(); g.fillStyle = '#fff3e0'; g.fill();
    g.restore();
    if (snap.gap.pumpkin) {
      g.setLineDash([4, 4]); g.strokeStyle = '#fff3e0'; g.lineWidth = 1.5;
      g.beginPath(); g.arc(x, y, r + 8, 0, Math.PI * 2); g.stroke(); g.setLineDash([]);
    }
    if (snap.cloaked) { g.strokeStyle = '#6fd0ff'; g.lineWidth = 2; g.beginPath(); g.arc(x, y, r + 4, 0, Math.PI * 2); g.stroke(); }
  }
}

// ---- 재생기 ----
function ReplayPlayer({ target, doc, session, engine, onBack }) {
  const canvasRef = useRef(null);
  const [ui, setUi] = useState(() => engine.snapshot());
  const duration = doc.meta.duration_ms;
  const levelName = session.name ?? `LEVEL ${doc.meta.level}`;
  const [showBoo, setShowBoo] = useState(BOO_ON_MAP);      // 부우 위치·길 표시 (기본은 정렬 확인 전이라 꺼짐)
  const showBooRef = useRef(showBoo);
  showBooRef.current = showBoo;

  useEffect(() => {
    const view = prepare(session, doc);
    const canvas = canvasRef.current;
    canvas.width = view.base.width; canvas.height = view.base.height;
    engine.play();                                                    // 열자마자 재생 (버튼을 누른 직후라 소리도 난다)
    let frame, last = performance.now(), lastUi = 0;
    const tick = (now) => {
      const { sounds } = engine.advance(now - last);
      last = now;
      for (const event of sounds) {
        const name = eventSound(event);
        if (name) playSfx(name).catch(() => {});                      // 소리 파일이 없거나 막혀도 재생은 계속된다
      }
      const snap = engine.snapshot();
      draw(canvas, view, session, snap, showBooRef.current);
      if (now - lastUi >= UI_PERIOD_MS || snap.ended) { lastUi = now; setUi(snap); }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(frame); stopGameSounds(); };
  }, [engine, session, doc]);

  const refresh = useCallback(() => setUi(engine.snapshot()), [engine]);
  const seekTo = useCallback((ms) => { engine.seek(ms); refresh(); }, [engine, refresh]);
  const toggle = useCallback(() => { engine.toggle(); refresh(); }, [engine, refresh]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.target.closest?.('button, input, select, textarea')) return;
      if (e.key === ' ') { e.preventDefault(); toggle(); }
      if (e.key === 'ArrowLeft') seekTo(engine.snapshot().t - SEEK_STEP_MS);
      if (e.key === 'ArrowRight') seekTo(engine.snapshot().t + SEEK_STEP_MS);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [engine, toggle, seekTo]);

  const clickBar = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    seekTo(ratioToTime((e.clientX - rect.left) / rect.width, duration));
  };
  const boo = booStateInfo(ui.bs);
  const total = { candies: session.candies?.length ?? 0, treats: session.treatZones?.length ?? 0 };

  return (
    <main className="page replay">
      <Panel title={`REPLAY · LEVEL ${doc.meta.level} ${levelName}`} className="replay-panel">
        <div className="rp-head">
          <strong>{target.nickname}</strong>
          <span className="muted">클리어 {formatTime((target.time ?? 0) * 1000)}</span>
          {doc.meta.mock && <span className="lb-mock">시험</span>}
        </div>
        <div className="rp-body">
          <div className="rp-map"><canvas ref={canvasRef} aria-label="리플레이 지도" /></div>
          <aside className="rp-side" aria-live="off">
            <div className="rp-chip" style={{ borderColor: boo.color }}>
              <span className="rp-dot" style={{ background: boo.color }} />부우 {boo.label}
            </div>
            <div className="rp-meter" title={`의심 게이지 ${Math.round(ui.sg * 100)}%`}>
              <span>의심</span><div><i style={{ width: `${ui.sg * 100}%`, background: boo.color }} /></div>
            </div>
            <ul className="rp-stats">
              <li>사탕 <b>{ui.progress.candies.length}/{total.candies}</b></li>
              {total.treats > 0 && <li>트릿존 <b>{ui.progress.treats.length}/{total.treats}</b></li>}
              <li>피격 <b>{ui.progress.hits}</b></li>
            </ul>
            <div className="rp-effects">
              {ui.frozen && <span className="rp-chip fx">⏳ 모래시계 — 부우가 멈춤</span>}
              {ui.cloaked && <span className="rp-chip fx">🧥 투명망토 중</span>}
              {ui.gap.pumpkin && <span className="rp-chip warn">위치 신호 없음 — 마지막 위치 유지</span>}
            </div>
            <button type="button" className={`rp-toggle${showBoo ? ' on' : ''}`} aria-pressed={showBoo} onClick={() => setShowBoo(!showBoo)}>
              {showBoo ? '부우 위치·길 숨기기' : '부우 위치·길 보기'}
            </button>
            <p className="muted rp-small">
              {showBoo ? '부우 위치는 지도 정렬을 확인하기 전이라 실제와 어긋나 보일 수 있습니다.' : '부우 위치는 지도 정렬을 확인하기 전이라 기본으로 숨겨 둡니다.'}
            </p>
          </aside>
        </div>

        <p className="rp-cap">
          타임라인 — 막대 색: 부우 상태 ({['patrol', 'suspect', 'chase', 'search'].map(key => (
            <span key={key} className="rp-legend"><i style={{ background: booStateInfo(key).color }} />{booStateInfo(key).label}</span>))}) · 점: 사건 (누르면 2초 전으로)
          {[...new Set(doc.events.map(event => event.kind))].filter(kind => kind !== 'RESUME').map(kind => (
            <span key={kind} className="rp-legend"><i className="dot" style={{ background: EVENT_INFO[kind]?.color }} />{EVENT_INFO[kind]?.label ?? kind}</span>))}
        </p>
        <div className="rp-timeline" onClick={clickBar} role="slider" tabIndex={0} aria-label="재생 위치"
          aria-valuemin={0} aria-valuemax={duration} aria-valuenow={Math.round(ui.t)}>
          <div className="rp-segments">
            {engine.segments.map((s, i) => (
              <span key={i} title={booStateInfo(s.state).label}
                style={{ left: `${s.from / duration * 100}%`, width: `${(s.to - s.from) / duration * 100}%`, background: booStateInfo(s.state).color }} />
            ))}
          </div>
          {engine.markers.filter(m => m.kind !== 'RESUME').map(m => (
            <button type="button" key={m.index} className="rp-marker" title={eventLabel(doc.events[m.index])}
              aria-label={eventLabel(doc.events[m.index])} style={{ left: `${m.ratio * 100}%`, background: EVENT_INFO[m.kind]?.color }}
              onClick={(e) => { e.stopPropagation(); engine.jumpToEvent(m.index); refresh(); }} />
          ))}
          <div className="rp-playhead" style={{ left: `${ui.t / duration * 100}%` }} />
        </div>
        <p className="rp-cap">부우 의심 게이지 (위로 갈수록 의심이 큼 — 1이 되면 추적)</p>
        <svg className="rp-gauge" viewBox="0 -3 1000 86" preserveAspectRatio="none" onClick={clickBar} role="img" aria-label="부우 의심 게이지">
          <polyline points={gaugePoints(engine.gauge, duration, 1000, 80)} />
          <line x1={ui.t / duration * 1000} x2={ui.t / duration * 1000} y1="-3" y2="83" />
        </svg>

        <div className="rp-controls">
          <button type="button" className="primary-button" onClick={onBack}>← 리더보드</button>
          <button type="button" className="rp-play" onClick={toggle} aria-label={ui.playing ? '일시정지' : '재생'}>
            {ui.playing ? '❚❚' : ui.ended ? '↺' : '▶'}
          </button>
          <button type="button" onClick={() => seekTo(0)} aria-label="처음으로">⏮</button>
          <span className="rp-speeds" role="group" aria-label="배속">
            {SPEEDS.map(speed => (
              <button type="button" key={speed} className={ui.speed === speed ? 'on' : ''}
                onClick={() => { engine.setSpeed(speed); refresh(); }}>{speed}×</button>
            ))}
          </span>
          <span className="rp-time">{formatTime(ui.t)} / {formatTime(duration)}</span>
        </div>
        <p className="muted rp-small">
          사건 시각·위치는 서버가 관측한 값의 근사입니다(약 ±0.2초). 2배속을 넘으면 효과음이 꺼집니다. 스페이스: 재생·정지, ←/→: 5초 이동.
        </p>
      </Panel>
    </main>
  );
}
