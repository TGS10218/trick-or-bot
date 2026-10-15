// 리플레이 화면(재생·비교)이 같이 쓰는 지도 그리기 도구: 벽 배경 캔버스와 좌표 변환.
// 화면(React)과 무관한 부분만 두었다. 재생 상태기계는 replayEngine.js, 표시용 순수 도우미는 replayView.js에 있다.

import { unpackOcc } from './geometry.js';
import { worldToCanvas } from './replayView.js';

export const COLORS = { floor: '#1c1424', wall: '#5d4468', trail: '#ff9345', trailOld: '#5a3b2a', candy: '#ffd36a', zone: '#7fd96b', gate: '#ff7ac8' };

/** 세션의 아이템은 {position: {x, y}} 또는 {x, y} 모양이다 */
export function itemPosition(item) {
  return { x: item.position?.x ?? item.x, y: item.position?.y ?? item.y };
}

/** 레벨 지도를 한 번 그려 둔다: 벽 배경 캔버스(base)와 map 좌표(m) → 캔버스 픽셀 변환(px, meters) */
export function prepareMap(session) {
  const { map } = session;
  const scale = Math.max(3, Math.round(640 / map.h));
  const px = (x, y) => worldToCanvas(map, x, y, scale);
  const meters = r => r / map.res * scale;
  const occ = unpackOcc(map);
  const base = document.createElement('canvas');
  base.width = map.w * scale; base.height = map.h * scale;
  const g = base.getContext('2d');
  g.fillStyle = COLORS.floor; g.fillRect(0, 0, base.width, base.height);
  g.fillStyle = COLORS.wall;
  for (let row = 0; row < map.h; row++) {
    for (let col = 0; col < map.w; col++) if (occ[row * map.w + col]) g.fillRect(col * scale, row * scale, scale, scale);
  }
  return { map, scale, px, meters, base };
}
