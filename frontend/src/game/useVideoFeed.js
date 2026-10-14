// /ws/video로 로봇 카메라 프레임을 받아 ImageBitmap 으로 넘기는 React 훅
// 백엔드가 WebSocket으로 쏘는 로봇 카메라 영상(JPEG 바이트)를 브라우저가 바로 그릴 수 있는 그림 객체로 바꿔서 건네줌

import { useEffect, useRef, useState } from 'react';

// /ws/video?robot= 프레임 = 44바이트 헤더 + JPEG (backend/app/protocol.py)
const HEADER = 44;
const wsUrl = (path) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}`;

// 로봇 카메라 영상을 받아 onFrame(ImageBitmap)으로 넘긴다. 디코딩 중에 온 프레임은 최신 1장만 남긴다.
// enabled가 false면 연결하지 않는다. 반환값 = {fps, kbps, live} (1초마다 갱신)
export function useVideoFeed(robot, onFrame, enabled = true) {
  const frameRef = useRef(onFrame);
  frameRef.current = onFrame;
  const [stats, setStats] = useState({ fps: 0, kbps: 0, live: false });

  useEffect(() => {
    if (!enabled) return undefined;
    let stopped = false, ws = null, retry = null;
    let pending = null, decoding = false, frames = 0, bytes = 0, lastFrameAt = 0;

    const decodeLatest = async () => {
      decoding = true;
      while (pending && !stopped) {
        const buf = pending;
        pending = null;
        try {
          const bmp = await createImageBitmap(new Blob([new Uint8Array(buf, HEADER)], { type: 'image/jpeg' }));
          if (!stopped) frameRef.current(bmp);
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
      setStats({ fps: 0, kbps: 0, live: false });
    };
  }, [robot, enabled]);

  return stats;
}
