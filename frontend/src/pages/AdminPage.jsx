// 관리자 로봇 제어 화면(/ws/admin). 상태 수신, 도킹·언도킹, 한 대씩 강제 회수(키보드·화면 패드),
// 두 로봇 비상 정지, 카메라 영상과 미니맵을 보여 준다.

import React, { useCallback, useEffect, useRef, useState } from 'react';
import RobotFeed from '../admin/RobotFeed.jsx';
import AdminMinimap from '../admin/AdminMinimap.jsx';

// 로봇 제어 화면 (/ws/admin): 상태 5 Hz 수신, 도킹·언도킹, 한 대씩 강제 회수, 두 로봇 비상 정지
const ROBOTS = [
  { id: 'boo', name: '부우', ns: '/robot1', role: '술래 · Nav2 자율 순찰', cam: 'CAM 01 · 부우 OAK-D' },
  { id: 'pumpkin', name: '펌킨', ns: '/robot2', role: '도망자 · 플레이어 웹 조작', cam: 'CAM 02 · 펌킨 OAK-D' },
];
const GAME_TEXT = { ready: '대기 중', run: '진행 중', paused: '일시 정지', clear: '클리어', over: '게임 오버' };
const KEY_BITS = { KeyW: 1, ArrowUp: 1, KeyA: 2, ArrowLeft: 2, KeyS: 4, ArrowDown: 4, KeyD: 8, ArrowRight: 8 };
const PAD = [
  { bit: 1, label: '▲', area: 'up' },
  { bit: 2, label: '◀', area: 'left' },
  { bit: 4, label: '▼', area: 'down' },
  { bit: 8, label: '▶', area: 'right' },
];
const HEARTBEAT_MS = 100;
const MAX_FAILED_CONNECTS = 3;  // 열리기 전에 연속으로 끊기면 토큰이 무효한 것으로 본다
const wsUrl = (path) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}`;

function modeOf(id, st) {
  const r = st?.robots?.[id];
  if (st?.estop) return { text: '비상 정지', tone: 'danger' };
  if (st?.manual === id) return { text: '강제 회수 중', tone: 'manual' };
  if (r?.dock_busy) return { text: r.dock_busy === 'undock' ? '언도킹 중' : '도킹 중', tone: 'busy' };
  if (r?.docked) return { text: '충전 중', tone: 'idle' };
  return id === 'boo' ? { text: '자율 순찰', tone: 'auto' } : { text: '플레이어 조작', tone: 'auto' };
}

function dockText(r) {
  if (r?.dock_busy) return r.dock_busy === 'undock' ? '언도킹 중…' : '도킹 중…';
  if (r?.docked == null) return '—';
  return r.docked ? '도킹됨' : '해제';
}

const IconDock = () => (
  <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2v8M4.5 6.5 8 10l3.5-3.5M3 13.5h10" /></svg>
);
const IconUndock = () => (
  <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 14V6M4.5 9.5 8 6l3.5 3.5M3 2.5h10" /></svg>
);
const IconWarn = () => (
  <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1.8 15 14H1L8 1.8ZM8 6.2v3.6M8 11.6v.4" /></svg>
);

export default function AdminPage({ token, onRelogin, onConnChange }) {
  const [conn, setConn] = useState('connecting');  // connecting | open | closed
  const [st, setSt] = useState(null);
  const [own, setOwn] = useState(false);
  const [toast, setToast] = useState(null);
  const [relogin, setRelogin] = useState(false);
  const [pressed, setPressed] = useState(0);
  const wsRef = useRef(null);
  const keyMask = useRef(0), padMask = useRef(0), sentMask = useRef(0);

  const send = useCallback((m) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(m));
  }, []);

  // 키보드·패드 입력을 합쳐 상태가 바뀔 때만 k를 보낸다
  const updateMask = useCallback(() => {
    const m = (keyMask.current | padMask.current) & 0xF;
    setPressed(m);
    if (m !== sentMask.current) {
      sentMask.current = m;
      send({ t: 'k', b: m });
    }
  }, [send]);

  const clearKeys = useCallback(() => {
    keyMask.current = 0;
    padMask.current = 0;
    updateMask();
  }, [updateMask]);

  // ---- /ws/admin 연결 ----
  useEffect(() => {
    let stopped = false, failures = 0, retry = null;
    const connect = () => {
      setConn('connecting');
      const ws = new WebSocket(wsUrl(`/ws/admin?token=${encodeURIComponent(token)}`));
      wsRef.current = ws;
      let opened = false;
      ws.onopen = () => { opened = true; failures = 0; setConn('open'); };
      ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.t === 'st') setSt(m);
        else if (m.t === 'own') setOwn(!!m.on);
        else if (m.t === 'msg') setToast({ text: m.text, ok: m.ok, n: Date.now() });
      };
      ws.onclose = () => {
        if (wsRef.current === ws) wsRef.current = null;
        setConn('closed');
        setOwn(false);
        if (stopped) return;
        if (!opened && ++failures >= MAX_FAILED_CONNECTS) { setRelogin(true); return; }
        retry = setTimeout(connect, 1000);
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      const ws = wsRef.current;
      if (ws) { ws.onclose = null; ws.close(); }
      wsRef.current = null;
    };
  }, [token]);

  // 서버가 회수를 풀었으면(비상 정지·다른 연결 등) 조작권도 없다
  const hasControl = own && !!st?.manual;
  const controlled = hasControl ? st.manual : null;

  // ---- 키보드: 조작권이 있을 때만 ----
  useEffect(() => {
    if (!hasControl) {
      keyMask.current = 0;
      padMask.current = 0;
      sentMask.current = 0;
      setPressed(0);
      return undefined;
    }
    const isTyping = (e) => ['INPUT', 'TEXTAREA'].includes(e.target?.tagName);
    const down = (e) => {
      const bit = KEY_BITS[e.code];
      if (!bit || isTyping(e)) return;
      e.preventDefault();
      keyMask.current |= bit;
      updateMask();
    };
    const up = (e) => {
      const bit = KEY_BITS[e.code];
      if (!bit) return;
      keyMask.current &= ~bit;
      updateMask();
    };
    const hb = setInterval(() => { if (sentMask.current) send({ t: 'h' }); }, HEARTBEAT_MS);
    window.addEventListener('keydown', down);
    window.addEventListener('keyup', up);
    window.addEventListener('blur', clearKeys);
    return () => {
      clearInterval(hb);
      window.removeEventListener('keydown', down);
      window.removeEventListener('keyup', up);
      window.removeEventListener('blur', clearKeys);
      clearKeys();
    };
  }, [hasControl, updateMask, clearKeys, send]);

  useEffect(() => { onConnChange?.(conn); }, [conn, onConnChange]);
  useEffect(() => () => onConnChange?.(null), [onConnChange]);

  useEffect(() => {
    if (!toast) return undefined;
    const t = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(t);
  }, [toast]);

  if (relogin) {
    return (
      <main className="page rc-relogin">
        <h1>다시 로그인해 주세요</h1>
        <p>관리자 연결이 거절되었습니다. 서버가 재시작되었거나 로그인이 만료되었을 수 있습니다.</p>
        <button className="primary-button" onClick={onRelogin}>다시 로그인</button>
      </main>
    );
  }

  const open = conn === 'open';
  const estop = !!st?.estop;

  const padHandlers = (bit) => ({
    onPointerDown: (e) => { e.currentTarget.setPointerCapture(e.pointerId); padMask.current |= bit; updateMask(); },
    onPointerUp: () => { padMask.current &= ~bit; updateMask(); },
    onPointerCancel: () => { padMask.current &= ~bit; updateMask(); },
    onLostPointerCapture: () => { padMask.current &= ~bit; updateMask(); },
  });

  return (
    <main className="page rc-page">
      <header className="rc-head">
        <div>
          <span className="rc-kicker">TRICK OR BOT · CONTROL ROOM</span>
          <h1>로봇 제어</h1>
          <p>도킹·언도킹과 강제 회수를 한 화면에서 합니다. 강제 회수는 한 번에 한 대만 할 수 있습니다.</p>
        </div>
        <div className="rc-head-right">
          <span className="rc-pill">회차 상태 · {GAME_TEXT[st?.game] ?? (open ? '—' : '연결 전')}</span>
          <button className={`rc-estop ${estop ? 'on' : ''}`} disabled={!open} onClick={() => send({ t: 'estop', on: !estop })}>
            <IconWarn />{estop ? '비상 정지 해제' : '두 로봇 비상 정지'}
          </button>
        </div>
      </header>

      {estop && (
        <div className="rc-banner" role="alert">
          비상 정지 중 — 두 로봇이 정지했고 강제 회수·도킹을 할 수 없습니다. 해제하면 자율 순찰과 플레이어 조작이 다시 시작됩니다.
        </div>
      )}
      {toast && <div key={toast.n} className={`rc-toast ${toast.ok ? 'ok' : 'err'}`}>{toast.text}</div>}

      <div className="rc-cards">
          {ROBOTS.map((robot) => {
            const r = st?.robots?.[robot.id];
            const mode = modeOf(robot.id, st);
            const isManual = st?.manual === robot.id;
            const mine = controlled === robot.id;
            const otherManual = st?.manual && !isManual;
            const busy = !!r?.dock_busy;
            const dockLocked = !open || estop || isManual || busy;
            return (
              <section key={robot.id} className={`panel rc-card ${isManual ? 'rc-card-manual' : ''}`}>
                <div className="rc-card-head">
                  <div>
                    <h2>{robot.name} 로봇 <small>{robot.ns}</small></h2>
                    <p>{robot.role}</p>
                  </div>
                  <span className={`rc-badge rc-badge-${mode.tone}`}>{mode.text}</span>
                </div>

                <RobotFeed robot={robot.id} label={robot.cam} />

                <dl className="rc-info">
                  <div><dt>배터리</dt><dd>{r?.battery == null ? '—' : Math.round(r.battery * 100)}%</dd></div>
                  <div><dt>도킹</dt><dd>{dockText(r)}</dd></div>
                  <div>
                    <dt>위치추정</dt>
                    <dd title={r?.pose ? `yaw ${Math.round((r.pose[2] * 180) / Math.PI)}°` : undefined}>
                      {r?.pose ? `${r.pose[0].toFixed(2)}, ${r.pose[1].toFixed(2)}` : '—'}
                    </dd>
                  </div>
                  <div>
                    <dt>통신</dt>
                    <dd>{!open ? '—' : r?.pose || r?.battery != null ? '수신 중' : '수신 없음'}</dd>
                  </div>
                </dl>

                <div className="rc-actions">
                  <button disabled={dockLocked || r?.docked === true} onClick={() => send({ t: 'dock', robot: robot.id })}><IconDock />도킹</button>
                  <button disabled={dockLocked || r?.docked === false} onClick={() => send({ t: 'undock', robot: robot.id })}><IconUndock />언도킹</button>
                  {mine ? (
                    <button className="rc-take on" onClick={() => send({ t: 'release' })}>회수 해제</button>
                  ) : (
                    <button
                      className="rc-take"
                      disabled={!open || estop || otherManual || isManual}
                      title={otherManual ? '다른 로봇을 회수 중입니다' : undefined}
                      onClick={() => send({ t: 'take', robot: robot.id })}
                    >
                      {otherManual ? '🔒 강제 회수' : '강제 회수'}
                    </button>
                  )}
                </div>

                {isManual && (
                  <div className="rc-manual">
                    {mine ? (
                      <>
                        <div className="rc-pad">
                          {PAD.map((p) => (
                            <button key={p.bit} className={`rc-pad-${p.area} ${pressed & p.bit ? 'on' : ''}`} {...padHandlers(p.bit)}>
                              {p.label}
                            </button>
                          ))}
                        </div>
                        <p>방향키 또는 W·A·S·D를 누르고 있는 동안 움직입니다. 키를 떼거나 창을 벗어나면 정지합니다.</p>
                      </>
                    ) : (
                      <p>다른 관리자 화면이 조작 중입니다.</p>
                    )}
                  </div>
                )}
              </section>
            );
          })}
      </div>

      <section className="panel rc-map-panel">
        <AdminMinimap robots={st?.robots} manual={st?.manual} />
      </section>
    </main>
  );
}
