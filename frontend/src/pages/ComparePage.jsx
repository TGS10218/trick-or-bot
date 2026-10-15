// 리플레이 비교 화면: 같은 레벨의 두 판(기준 A, 비교 B)을 한 지도에 겹쳐 같은 시계로 동시에 재생하고, 사건 시각을 표로 비교한다.
// 재생 상태기계는 판마다 하나씩(game/replayEngine.js) 두고 같은 시간만큼 함께 진행한다. 먼저 끝난 판은 마지막 위치에 선다.
// 부우는 지도 정렬 확인 전이라 그리지 않는다 (재생 화면의 "부우 위치·길 보기"에서만 켤 수 있다).

import React, { useCallback, useEffect, useRef, useState } from 'react';
import './replay.css';
import Panel from '../components/Panel.jsx';
import { COLORS, itemPosition, prepareMap } from '../game/replayCanvas.js';
import { createReplayEngine, DEFAULT_SPEED, SPEEDS } from '../game/replayEngine.js';
import { cellText, compareRows, diffText, formatTime, ratioToTime, replayErrorMessage } from '../game/replayView.js';

const UI_PERIOD_MS = 100;   // 글자·타임라인은 0.1초마다 갱신하고, 지도는 매 프레임 그린다
const SEEK_STEP_MS = 5000;  // 방향키로 건너뛰는 시간
const JUMP_BACK_MS = 2000;  // 표의 항목을 누르면 그 시각 2초 전으로 건너뛴다
const PLAYERS = [{ tag: '기준', color: '#ff8a2a' }, { tag: '비교', color: '#4fd8ff' }];

// ---- 불러오기: 두 판의 리플레이 본문과 그 레벨의 지도 ----
export default function ComparePage({ a, b, onBack }) {
  const [loaded, setLoaded] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const docs = await Promise.all([a, b].map(async (target) => {
          const res = await fetch(`/api/replays/${target.id}`);
          if (!res.ok) throw new Error(replayErrorMessage(res.status));
          return res.json();
        }));
        if (docs[0].meta.level !== docs[1].meta.level || docs[0].meta.level_fp !== docs[1].meta.level_fp) {
          throw new Error('서로 다른 레벨(또는 버전)의 기록이라 비교할 수 없습니다.');
        }
        const sres = await fetch(`/api/session?lv=${docs[0].meta.level}`);
        if (!sres.ok) throw new Error('지도를 불러오지 못했습니다.');
        const session = await sres.json();
        const engines = docs.map((doc) => {
          const engine = createReplayEngine(doc);             // 부우는 그리지 않으므로 booOnMap은 켜지 않는다
          engine.setSpeed(DEFAULT_SPEED);
          return engine;
        });
        if (!cancelled) setLoaded({ docs, session, engines });
      } catch (e) {
        if (!cancelled) setError(e instanceof TypeError ? '리플레이 형식이 올바르지 않습니다.' : e.message);
      }
    })();
    return () => { cancelled = true; };
  }, [a.id, b.id]);

  if (error) return <Shell onBack={onBack}><p className="muted" role="alert">{error}</p></Shell>;
  if (!loaded) return <Shell onBack={onBack}><p className="muted">두 판을 불러오는 중…</p></Shell>;
  return <ComparePlayer key={`${a.id}-${b.id}`} a={a} b={b} {...loaded} onBack={onBack} />;
}

function Shell({ children, onBack }) {
  return (
    <main className="page replay">
      <Panel title="COMPARE" className="replay-panel">
        {children}
        <div className="home-action-row"><span />
          <button type="button" className="primary-button" onClick={onBack}>← 리더보드로</button>
        </div>
      </Panel>
    </main>
  );
}

// ---- 지도에 그리기 ----
function prepare(session, docs) {
  const { px, meters, base } = prepareMap(session);
  const paths = docs.map(doc => doc.tracks.pumpkin.map(point => ({ t: point[0], xy: px(point[1], point[2]) })));
  const gapSets = docs.map(doc => new Set((doc.gaps?.pumpkin ?? []).map(gap => `${gap[0]}-${gap[1]}`)));
  const stroke = (g, i, upTo, alpha) => {                    // i번째 판이 upTo까지 지나온 길. 위치 없음 구간은 점선
    g.strokeStyle = PLAYERS[i].color; g.lineWidth = i === 1 ? 5.5 : 2.5; g.lineJoin = 'round'; g.globalAlpha = alpha;   // 비교(B)는 굵게 깔아 두 길이 겹쳐도 보인다
    for (let k = 1; k < paths[i].length && paths[i][k].t <= upTo; k++) {
      g.setLineDash(gapSets[i].has(`${paths[i][k - 1].t}-${paths[i][k].t}`) ? [3, 4] : []);
      g.beginPath(); g.moveTo(...paths[i][k - 1].xy); g.lineTo(...paths[i][k].xy); g.stroke();
    }
    g.setLineDash([]); g.globalAlpha = 1;
  };
  const layer = document.createElement('canvas');            // 두 판의 전체 길을 흐리게 미리 그려 둔다
  layer.width = base.width; layer.height = base.height;
  const lg = layer.getContext('2d');
  stroke(lg, 1, Infinity, 0.3);
  stroke(lg, 0, Infinity, 0.3);
  return { px, meters, base, layer, stroke };
}

function draw(canvas, view, session, snaps) {
  const { px, meters, base, layer, stroke } = view;
  const g = canvas.getContext('2d');
  g.drawImage(base, 0, 0);
  g.drawImage(layer, 0, 0);
  stroke(g, 1, snaps[1].t, 1);
  stroke(g, 0, snaps[0].t, 1);
  // 탈출문·트릿존·아이템·사탕 (두 판의 진행이 달라서 진행과 상관없이 모두 그린다)
  const gate = session.gate;
  g.strokeStyle = COLORS.gate; g.lineWidth = 2; g.beginPath();
  g.arc(...px(gate.x, gate.y), meters(gate.zoneR ?? 0.3), 0, Math.PI * 2); g.stroke();
  g.font = '16px sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText('🚪', ...px(gate.x, gate.y));
  for (const zone of session.treatZones ?? []) {
    g.beginPath(); g.arc(...px(zone.x, zone.y), meters(zone.r), 0, Math.PI * 2);
    g.fillStyle = 'rgba(127,217,107,0.08)'; g.fill();
    g.strokeStyle = COLORS.zone; g.lineWidth = 2; g.stroke();
  }
  for (const item of session.items ?? []) {
    const { x, y } = itemPosition(item);
    if (Number.isFinite(x)) g.fillText(item.kind === 'cloak' ? '🧥' : '⏳', ...px(x, y));
  }
  for (const candy of session.candies ?? []) {
    g.beginPath(); g.arc(...px(candy.x, candy.y), 5, 0, Math.PI * 2); g.fillStyle = COLORS.candy; g.fill();
  }
  // 펌킨 두 마리: 비교(B)를 먼저, 기준(A)을 위에 그린다. 색으로 구분하고 위치가 끊긴 동안은 점선 고리
  for (const i of [1, 0]) {
    const pose = snaps[i].pumpkin;
    if (!pose) continue;
    const [x, y] = px(pose.x, pose.y);
    const r = Math.max(7, meters(0.17)) + (i === 1 ? 3 : 0);    // 비교(B)는 조금 크게 그려 겹쳐도 보인다
    g.save();
    g.globalAlpha = snaps[i].cloaked ? 0.45 : snaps[i].gap.pumpkin ? 0.7 : 1;
    g.beginPath(); g.arc(x, y, r, 0, Math.PI * 2); g.fillStyle = PLAYERS[i].color; g.fill();
    g.strokeStyle = '#fff3e0'; g.lineWidth = 2; g.stroke();
    g.beginPath();                                                    // 진행 방향 (map의 y가 위쪽이라 화면 y는 반대)
    g.moveTo(x + Math.cos(-pose.yaw) * (r + 5), y + Math.sin(-pose.yaw) * (r + 5));
    g.lineTo(x + Math.cos(-pose.yaw + 2.5) * r, y + Math.sin(-pose.yaw + 2.5) * r);
    g.lineTo(x + Math.cos(-pose.yaw - 2.5) * r, y + Math.sin(-pose.yaw - 2.5) * r);
    g.closePath(); g.fillStyle = '#fff3e0'; g.fill();
    g.restore();
    if (snaps[i].gap.pumpkin) {
      g.setLineDash([4, 4]); g.strokeStyle = '#fff3e0'; g.lineWidth = 1.5;
      g.beginPath(); g.arc(x, y, r + 8, 0, Math.PI * 2); g.stroke(); g.setLineDash([]);
    }
  }
}

// ---- 재생기 ----
function ComparePlayer({ a, b, docs, session, engines, onBack }) {
  const canvasRef = useRef(null);
  const playingRef = useRef(true);                                    // 사용자가 원하는 재생 상태 (열자마자 재생)
  const duration = Math.max(docs[0].meta.duration_ms, docs[1].meta.duration_ms);
  const read = useCallback(() => {
    const snaps = engines.map(engine => engine.snapshot());
    return { snaps, t: Math.max(snaps[0].t, snaps[1].t), ended: snaps.every(s => s.ended), speed: snaps[0].speed, playing: playingRef.current };
  }, [engines]);
  const [ui, setUi] = useState(() => read());
  const targets = [a, b];
  const rows = [{ label: '전체 시간', kind: 'time', a: a.time * 1000, b: b.time * 1000 }, ...compareRows(docs[0], docs[1])];

  useEffect(() => {
    const view = prepare(session, docs);
    const canvas = canvasRef.current;
    canvas.width = view.base.width; canvas.height = view.base.height;
    let frame, last = performance.now(), lastUi = 0;
    const tick = (now) => {
      const dt = now - last;
      last = now;
      if (playingRef.current) {
        for (const engine of engines) {
          const snap = engine.snapshot();
          if (!snap.ended && !snap.playing) engine.play();           // 건너뛰기로 되살아난 쪽도 다시 흐르게 한다
          engine.advance(dt);
        }
        if (engines.every(engine => engine.snapshot().ended)) playingRef.current = false;
      }
      const cur = read();
      draw(canvas, view, session, cur.snaps);
      if (now - lastUi >= UI_PERIOD_MS || cur.ended) { lastUi = now; setUi(cur); }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [engines, session, docs, read]);

  const refresh = useCallback(() => setUi(read()), [read]);
  const seekTo = useCallback((ms) => { engines.forEach(engine => engine.seek(ms)); refresh(); }, [engines, refresh]);
  const toggle = useCallback(() => {
    if (playingRef.current) {
      playingRef.current = false;
      engines.forEach(engine => engine.pause());
    } else {
      if (engines.every(engine => engine.snapshot().ended)) engines.forEach(engine => engine.seek(0));   // 끝난 뒤의 재생은 처음부터
      playingRef.current = true;
    }
    refresh();
  }, [engines, refresh]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.target.closest?.('button, input, select, textarea')) return;
      if (e.key === ' ') { e.preventDefault(); toggle(); }
      if (e.key === 'ArrowLeft') seekTo(read().t - SEEK_STEP_MS);
      if (e.key === 'ArrowRight') seekTo(read().t + SEEK_STEP_MS);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [toggle, seekTo, read]);

  const clickBar = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    seekTo(ratioToTime((e.clientX - rect.left) / rect.width, duration));
  };

  return (
    <main className="page replay">
      <Panel title={`COMPARE · LEVEL ${docs[0].meta.level} ${session.name ?? ''}`} className="replay-panel">
        <div className="rp-head">
          {targets.map((target, i) => (
            <span key={target.id} className="cmp-who" style={{ borderColor: PLAYERS[i].color }}>
              <i style={{ background: PLAYERS[i].color }} />{PLAYERS[i].tag} <strong>{target.nickname}</strong>
              <span className="muted">{formatTime(target.time * 1000)}</span>
              {docs[i].meta.mock && <span className="lb-mock">시험</span>}
            </span>
          ))}
        </div>
        <div className="rp-body">
          <div className="rp-map"><canvas ref={canvasRef} aria-label="리플레이 비교 지도" /></div>
          <aside className="rp-side">
            <table className="cmp-table">
              <thead>
                <tr><th>항목</th>
                  {targets.map((target, i) => <th key={target.id} style={{ color: PLAYERS[i].color }}>{target.nickname}</th>)}
                  <th title="비교 − 기준 (+는 비교한 판이 더 늦거나 많음)">차이</th></tr>
              </thead>
              <tbody>
                {rows.map(row => {
                  const when = Math.min(row.a ?? Infinity, row.b ?? Infinity);
                  const jump = row.kind === 'time' && Number.isFinite(when);
                  return (
                    <tr key={row.label} className={jump ? 'jump' : ''} onClick={jump ? () => seekTo(Math.max(0, when - JUMP_BACK_MS)) : undefined}
                      title={jump ? '누르면 그 시점 2초 전으로 이동' : undefined}>
                      <td>{row.label}</td><td>{cellText(row, row.a)}</td><td>{cellText(row, row.b)}</td><td className="diff">{diffText(row)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="muted rp-small">차이 = 비교 − 기준 (+는 비교한 판이 더 늦거나 많음). 항목을 누르면 그 시점 2초 전으로 이동합니다.</p>
          </aside>
        </div>

        <p className="rp-cap">타임라인 — 위: {PLAYERS[0].tag}, 아래: {PLAYERS[1].tag} (막대 길이 = 그 판의 길이)</p>
        <div className="rp-timeline cmp-timeline" onClick={clickBar} role="slider" tabIndex={0} aria-label="재생 위치"
          aria-valuemin={0} aria-valuemax={duration} aria-valuenow={Math.round(ui.t)}>
          {docs.map((doc, i) => (
            <span key={i} className="cmp-bar" style={{ top: i === 0 ? 0 : '50%', width: `${doc.meta.duration_ms / duration * 100}%`, background: PLAYERS[i].color }} />
          ))}
          <div className="rp-playhead" style={{ left: `${ui.t / duration * 100}%` }} />
        </div>

        <div className="rp-controls">
          <button type="button" className="primary-button" onClick={onBack}>← 리더보드</button>
          <button type="button" className="rp-play" onClick={toggle} aria-label={ui.playing ? '일시정지' : '재생'}>
            {ui.playing ? '❚❚' : ui.ended ? '↺' : '▶'}
          </button>
          <button type="button" onClick={() => seekTo(0)} aria-label="처음으로">⏮</button>
          <span className="rp-speeds" role="group" aria-label="배속">
            {SPEEDS.map(speed => (
              <button type="button" key={speed} className={ui.speed === speed ? 'on' : ''}
                onClick={() => { engines.forEach(engine => engine.setSpeed(speed)); refresh(); }}>{speed}×</button>
            ))}
          </span>
          <span className="rp-time">{formatTime(ui.t)} / {formatTime(duration)}</span>
        </div>
        <p className="muted rp-small">
          두 판을 같은 시계로 동시에 재생합니다. 먼저 끝난 판은 마지막 위치에 섭니다. 스페이스: 재생·정지, ←/→: 5초 이동.
        </p>
      </Panel>
    </main>
  );
}
