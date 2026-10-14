// 관리자 화면의 로봇 카메라 패널. /ws/video 프레임을 canvas 에 비율을 유지해 그린다.

import React, { useRef } from 'react';
import { useVideoFeed } from '../game/useVideoFeed.js';

// 로봇 카메라 영상. canvas에 비율 유지(contain)로 그린다
export default function RobotFeed({ robot, label }) {
  const canvasRef = useRef(null);
  const stats = useVideoFeed(robot, (bmp) => {
    const c = canvasRef.current;
    if (!c) return;
    const dpr = devicePixelRatio || 1;
    const W = Math.round(c.clientWidth * dpr), H = Math.round(c.clientHeight * dpr);
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    const g = c.getContext('2d');
    const k = Math.min(W / bmp.width, H / bmp.height);
    const dw = bmp.width * k, dh = bmp.height * k;
    g.fillStyle = '#000';
    g.fillRect(0, 0, W, H);
    g.drawImage(bmp, (W - dw) / 2, (H - dh) / 2, dw, dh);
  });

  return (
    <div className="rc-feed">
      <canvas ref={canvasRef} />
      {!stats.live && (
        <div className="rc-feed-empty">
          <svg viewBox="0 0 32 24" aria-hidden="true"><rect x="1.5" y="3.5" width="21" height="17" rx="3" /><path d="m22.5 10 8-5v14l-8-5" /></svg>
          <strong>영상 연결 전</strong>
          <span>1인칭 카메라 스트림이 이 자리에 표시됩니다</span>
        </div>
      )}
      <span className="rc-feed-label"><i />{label}</span>
      <span className="rc-feed-stats">{stats.live ? `${stats.fps} fps · ${stats.kbps} kbps` : '— fps · — kbps'}</span>
    </div>
  );
}
