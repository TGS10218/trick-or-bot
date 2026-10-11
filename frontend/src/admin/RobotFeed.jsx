import React, { useEffect, useRef, useState } from 'react';

// /ws/video?robot= 프레임 = 44바이트 헤더 + JPEG (backend/app/protocol.py)
const HEADER = 44;
const wsUrl = (path) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}`;

// 로봇 카메라 영상. 디코딩 중에 온 프레임은 최신 1장만 남기고, canvas에 비율 유지(contain)로 그린다
export default function RobotFeed({ robot, label }) {
  const canvasRef = useRef(null);
  const [stats, setStats] = useState({ fps: 0, kbps: 0, live: false });

  useEffect(() => {
    let stopped = false, ws = null, retry = null;
    let pending = null, decoding = false, frames = 0, bytes = 0, lastFrameAt = 0;

    const draw = (bmp) => {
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
    };

    const decodeLatest = async () => {
      decoding = true;
      while (pending && !stopped) {
        const buf = pending;
        pending = null;
        try {
          const bmp = await createImageBitmap(new Blob([new Uint8Array(buf, HEADER)], { type: 'image/jpeg' }));
          if (!stopped) draw(bmp);
          bmp.close();
          frames++;
          if (!lastFrameAt) setStats((v) => ({ ...v, live: true }));  // 첫 프레임은 1초 측정을 기다리지 않고 바로 표시
          lastFrameAt = performance.now();
        } catch (err) {
          console.warn(`${robot} JPEG 디코딩 실패`, err);
        }
      }
      decoding = false;
    };

    const connect = () => {
      ws = new WebSocket(wsUrl(`/ws/video?robot=${robot}`));
      ws.binaryType = 'arraybuffer';
      ws.onmessage = (e) => {
        bytes += e.data.byteLength;
        pending = e.data;
        if (!decoding) decodeLatest();
      };
      ws.onclose = () => { if (!stopped) retry = setTimeout(connect, 1000); };
    };
    connect();

    const meter = setInterval(() => {
      setStats({ fps: frames, kbps: Math.round((bytes * 8) / 1000), live: performance.now() - lastFrameAt < 2000 });
      frames = 0;
      bytes = 0;
    }, 1000);

    return () => {
      stopped = true;
      clearTimeout(retry);
      clearInterval(meter);
      if (ws) { ws.onclose = null; ws.close(); }
    };
  }, [robot]);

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
