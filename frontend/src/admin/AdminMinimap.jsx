import React, { useEffect, useRef, useState } from 'react';
import { unpackOcc } from '../game/geometry.js';

const COLORS = { boo: '#b693e3', pumpkin: '#ff882e' };

// 관리자용 전체 지도: /api/session의 점유 격자 위에 사탕·탈출문·두 로봇(방향선 포함)을 그린다.
// 가로로 꽉 채우고 높이는 맵 비율을 따른다. 회수 중인 로봇에는 주황 고리를 두른다.
export default function AdminMinimap({ robots, manual }) {
  const boxRef = useRef(null);
  const canvasRef = useRef(null);
  const [session, setSession] = useState(null);
  const [error, setError] = useState('');
  const [width, setWidth] = useState(0);

  useEffect(() => {
    let alive = true;
    fetch('/api/session?lv=1')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((s) => { if (alive) setSession({ ...s, occ: unpackOcc(s.map) }); })
      .catch((e) => { if (alive) setError(`지도를 불러오지 못했습니다 (${e.message})`); });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    const box = boxRef.current;
    if (!box) return undefined;
    const ro = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    ro.observe(box);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const c = canvasRef.current;
    if (!c || !session || !width) return;
    const m = session.map;
    const dpr = devicePixelRatio || 1;
    const cssH = (width * m.h) / m.w;
    c.style.height = `${cssH}px`;
    c.width = Math.round(width * dpr);
    c.height = Math.round(cssH * dpr);
    const g = c.getContext('2d');
    const k = c.width / m.w;  // 셀 하나의 픽셀 크기
    const px = (x, y) => [((x - m.ox) / m.res) * k, (m.h - (y - m.oy) / m.res) * k];
    const r = (meters) => (meters / m.res) * k;

    g.fillStyle = '#140f1d';
    g.fillRect(0, 0, c.width, c.height);
    g.fillStyle = '#6e5577';
    for (let row = 0; row < m.h; row++) {
      for (let col = 0; col < m.w; col++) {
        if (session.occ[row * m.w + col]) g.fillRect(col * k, row * k, Math.ceil(k), Math.ceil(k));
      }
    }

    // 탈출문
    const [gx, gy] = px(session.gate.x, session.gate.y);
    const gs = Math.max(r(0.25), 6 * dpr);
    g.strokeStyle = '#7fe0a8';
    g.lineWidth = 2 * dpr;
    g.strokeRect(gx - gs / 2, gy - gs / 2, gs, gs);

    // 사탕
    g.fillStyle = '#ffd36b';
    for (const candy of session.candies) {
      const [cx, cy] = px(candy.x, candy.y);
      g.beginPath();
      g.arc(cx, cy, Math.max(r(0.06), 3 * dpr), 0, Math.PI * 2);
      g.fill();
    }

    // 로봇: 원 + 방향선, 회수 중이면 주황 고리
    for (const name of ['boo', 'pumpkin']) {
      const pose = robots?.[name]?.pose;
      if (!pose) continue;
      const [x, y] = px(pose[0], pose[1]);
      const rr = Math.max(r(0.17), 6 * dpr);
      g.fillStyle = COLORS[name];
      g.beginPath();
      g.arc(x, y, rr, 0, Math.PI * 2);
      g.fill();
      g.strokeStyle = '#fff';
      g.lineWidth = 2 * dpr;
      g.beginPath();
      g.moveTo(x, y);
      g.lineTo(x + Math.cos(pose[2]) * rr * 1.8, y - Math.sin(pose[2]) * rr * 1.8);  // 화면 y는 아래로
      g.stroke();
      if (manual === name) {
        g.strokeStyle = '#ffb34a';
        g.lineWidth = 3 * dpr;
        g.beginPath();
        g.arc(x, y, rr + 5 * dpr, 0, Math.PI * 2);
        g.stroke();
      }
    }
  }, [session, width, robots, manual]);

  return (
    <div className="rc-minimap" ref={boxRef}>
      {error ? <p className="rc-minimap-error">{error}</p> : <canvas ref={canvasRef} />}
      <div className="rc-minimap-key">
        <span><i style={{ background: COLORS.boo }} />부우</span>
        <span><i style={{ background: COLORS.pumpkin }} />펌킨</span>
        <span><i className="rc-key-candy" />사탕</span>
        <span><i className="rc-key-gate" />탈출문</span>
      </div>
    </div>
  );
}
