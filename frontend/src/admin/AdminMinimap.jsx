// 관리자용 탑뷰 미니맵. 지도 위에 사탕·탈출문·두 로봇의 위치와 방향을 그린다.

import React, { useEffect, useRef, useState } from 'react';
import { unpackOcc } from '../game/geometry.js';

const C = {
  bg: '#130c1a', wall: '#b3a6e6', candy: '#ff6fa8', gate: '#b980ff',
  pumpkin: '#ff882e', boo: '#f4f0fa', ring: '#ffb34a', text: '#f4e9f7', muted: '#c9b6d2',
};

// 관리자용 탑뷰 미니맵: /api/session의 점유 격자 위에 사탕·탈출문·펌킨 시작 위치·두 로봇(방향선 포함)을 그린다.
// 패널 가로를 꽉 채우고 높이는 맵 비율을 따른다. 세로로 긴 맵은 시계 방향으로 90° 돌려 가로로 그린다.
// 회수 중인 로봇에는 주황 고리를 두른다.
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

  const rotated = session ? session.map.h > session.map.w : false;

  useEffect(() => {
    const c = canvasRef.current;
    if (!c || !session || !width) return;
    const m = session.map;
    const cols = rotated ? m.h : m.w, rows = rotated ? m.w : m.h;  // 화면에 그릴 격자 크기
    const dpr = devicePixelRatio || 1;
    const cssH = (width * rows) / cols;
    c.style.height = `${cssH}px`;
    c.width = Math.round(width * dpr);
    c.height = Math.round(cssH * dpr);
    const g = c.getContext('2d');
    const k = c.width / cols;  // 셀 하나의 픽셀 크기
    // 격자 (col, row: 0행 = 맵 위쪽) → 화면 셀. 회전은 시계 방향 90°
    const cell = (col, row) => (rotated ? [m.h - row, col] : [col, row]);
    const px = (x, y) => {
      const [cx, cy] = cell((x - m.ox) / m.res, m.h - (y - m.oy) / m.res);
      return [cx * k, cy * k];
    };
    const r = (meters) => (meters / m.res) * k;
    const label = (text, x, y, color, align = 'center', baseline = 'top') => {
      g.font = `700 ${Math.round(15 * dpr)}px 'Noto Sans KR', sans-serif`;
      g.textAlign = align;
      g.textBaseline = baseline;
      g.fillStyle = color;
      g.fillText(text, x, y);
    };

    g.fillStyle = C.bg;
    g.fillRect(0, 0, c.width, c.height);
    g.fillStyle = C.wall;
    for (let row = 0; row < m.h; row++) {
      for (let col = 0; col < m.w; col++) {
        if (!session.occ[row * m.w + col]) continue;
        const [sx, sy] = rotated ? [m.h - 1 - row, col] : [col, row];
        g.fillRect(sx * k, sy * k, Math.ceil(k), Math.ceil(k));
      }
    }

    // 펌킨 시작 위치: 점선 원
    if (session.pumpkinStart) {
      const [sx, sy] = px(session.pumpkinStart.x, session.pumpkinStart.y);
      const sr = Math.max(r(0.2), 12 * dpr);
      g.save();
      g.setLineDash([4 * dpr, 4 * dpr]);
      g.strokeStyle = C.muted;
      g.lineWidth = 2 * dpr;
      g.beginPath();
      g.arc(sx, sy, sr, 0, Math.PI * 2);
      g.stroke();
      g.restore();
      label('펌킨 시작', sx - sr - 10 * dpr, sy, C.muted, 'right', 'middle');  // 펌킨 이름표와 겹치지 않게 왼쪽에
    }

    // 탈출문: 보라 사각형 + 이름
    const [gx, gy] = px(session.gate.x, session.gate.y);
    const gw = Math.max(r(0.3), 26 * dpr), gh = gw * 0.62;
    g.fillStyle = C.gate;
    g.beginPath();
    g.roundRect(gx - gw / 2, gy - gh / 2, gw, gh, 3 * dpr);
    g.fill();
    label('탈출문', gx, gy + gh / 2 + 6 * dpr, C.text);

    // 사탕: 분홍 마름모
    g.fillStyle = C.candy;
    for (const candy of session.candies) {
      const [cx, cy] = px(candy.x, candy.y);
      const d = Math.max(r(0.08), 11 * dpr);
      g.beginPath();
      g.moveTo(cx, cy - d);
      g.lineTo(cx + d, cy);
      g.lineTo(cx, cy + d);
      g.lineTo(cx - d, cy);
      g.closePath();
      g.fill();
    }

    // 로봇: 원 + 방향선 + 이름, 회수 중이면 주황 고리
    for (const [name, text] of [['boo', '부우'], ['pumpkin', '펌킨']]) {
      const pose = robots?.[name]?.pose;
      if (!pose) continue;
      const [x, y] = px(pose[0], pose[1]);
      const [hx, hy] = px(pose[0] + Math.cos(pose[2]) * 0.3, pose[1] + Math.sin(pose[2]) * 0.3);
      const rr = Math.max(r(0.12), 16 * dpr);
      const color = name === 'pumpkin' ? C.pumpkin : C.boo;
      const len = Math.hypot(hx - x, hy - y) || 1;
      g.strokeStyle = color;
      g.lineWidth = 3 * dpr;
      g.beginPath();
      g.moveTo(x, y);
      g.lineTo(x + ((hx - x) / len) * rr * 2.1, y + ((hy - y) / len) * rr * 2.1);
      g.stroke();
      g.fillStyle = color;
      g.beginPath();
      g.arc(x, y, rr, 0, Math.PI * 2);
      g.fill();
      if (name === 'pumpkin') {
        g.strokeStyle = '#fff';
        g.lineWidth = 2.5 * dpr;
        g.stroke();
      }
      if (manual === name) {
        g.strokeStyle = C.ring;
        g.lineWidth = 3 * dpr;
        g.beginPath();
        g.arc(x, y, rr + 6 * dpr, 0, Math.PI * 2);
        g.stroke();
      }
      label(text, x, y + rr + (manual === name ? 9 : 5) * dpr, name === 'pumpkin' ? C.pumpkin : C.text);
    }
  }, [session, width, robots, manual, rotated]);

  return (
    <div className="rc-minimap">
      <div className="rc-minimap-head">
        <h2>탑뷰 미니맵 · 운영자 전용</h2>
        <div className="rc-minimap-key">
          <span><i className="rc-key-pumpkin" />펌킨 /robot2</span>
          <span><i className="rc-key-boo" />부우 /robot1</span>
          <span><i className="rc-key-candy" />사탕</span>
          <span><i className="rc-key-gate" />탈출문</span>
        </div>
      </div>
      <div className="rc-minimap-box" ref={boxRef}>
        {error ? <p className="rc-minimap-error">{error}</p> : <canvas ref={canvasRef} />}
      </div>
      <p className="rc-minimap-note">
        두 로봇 위치는 5 Hz로 갱신됩니다. 강제 회수 중인 로봇은 주황 고리로 표시됩니다.
        {rotated && ' 지도는 시계 방향으로 90° 돌려 표시합니다.'}
      </p>
    </div>
  );
}
