// 탈출문(EXIT) 3D 모델. 서버가 준 중심·반경을 그대로 쓰고, yaw 는 문 그림에만 적용한다.

import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { toWorld, yawToRotY } from './quarterProjection.js';

// Exact server center/radius; yaw rotates door artwork only, never the ring.
// 문 폭은 탈출존 반경에서 정한다. 원이 통로에 맞으면 문도 벽에 걸치지 않는다.
const POST = 0.045;                         // 기둥 굵기 (m)
export function createExitModel(gate, theme) {
  const group = new THREE.Group(), frame = new THREE.Group();
  frame.position.copy(toWorld(gate.x, gate.y));
  frame.rotation.y = yawToRotY(gate.yaw ?? 0);
  const half = gate.zoneR - POST / 2;       // 기둥 중심까지 거리: 기둥 바깥면 = 원 테두리
  const inner = 2 * (half - POST / 2);      // 기둥 사이 안쪽 폭 = 문짝 폭
  const material = new THREE.MeshStandardMaterial({ color: theme.trim, roughness: 0.95 });
  const postGeometry = new RoundedBoxGeometry(POST, 0.38, POST, 2, 0.012);
  for (const z of [-half, half]) {
    const post = new THREE.Mesh(postGeometry, material);
    post.position.set(0, 0.19, z); post.castShadow = true; frame.add(post);
  }
  const top = new THREE.Mesh(new RoundedBoxGeometry(POST, 0.05, 2 * half + POST, 2, 0.012), material);
  top.position.y = 0.40; frame.add(top);
  const pivot = new THREE.Group(); pivot.position.z = -inner / 2;
  const door = new THREE.Mesh(new RoundedBoxGeometry(0.025, 0.30, inner, 2, 0.008),
    new THREE.MeshStandardMaterial({ color: theme.cloth, roughness: 1, transparent: true, opacity: 0.7 }));
  door.position.set(0, 0.17, inner / 2); pivot.add(door); frame.add(pivot); group.add(frame);
  const zone = new THREE.Group(); zone.position.copy(toWorld(gate.x, gate.y, 0.012));
  const ringMaterial = new THREE.MeshBasicMaterial({ color: 0xff5368, transparent: true, opacity: 0.9, depthWrite: false });
  const fillMaterial = ringMaterial.clone(); fillMaterial.opacity = 0.16;
  const ring = new THREE.Mesh(new THREE.RingGeometry(gate.zoneR * 0.92, gate.zoneR, 64), ringMaterial);
  const fill = new THREE.Mesh(new THREE.CircleGeometry(gate.zoneR * 0.92, 64), fillMaterial);
  ring.rotation.x = fill.rotation.x = -Math.PI / 2; zone.add(ring, fill); group.add(zone);
  const canvas = document.createElement('canvas'); canvas.width = 256; canvas.height = 96;
  const context = canvas.getContext('2d');
  context.fillStyle = '#171321'; context.beginPath(); context.roundRect(0, 0, 256, 96, 22); context.fill();
  context.strokeStyle = '#ffffff'; context.lineWidth = 3; context.stroke();
  context.fillStyle = '#ffffff'; context.font = 'bold 58px sans-serif'; context.textAlign = 'center';
  context.fillText('EXIT', 128, 68);
  const texture = new THREE.CanvasTexture(canvas); texture.colorSpace = THREE.SRGBColorSpace;
  const label = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, color: 0xff5368, depthWrite: false }));
  label.position.copy(toWorld(gate.x, gate.y, 0.52)); label.scale.set(0.34, 0.128, 1); group.add(label);
  let doorOpen = 0, doorTarget = 0;
  return {
    group,
    setEnabled(enabled) {
      const color = enabled ? 0x6fffad : 0xff5368;
      ringMaterial.color.setHex(color); fillMaterial.color.setHex(color); label.material.color.setHex(color);
      doorTarget = enabled ? 1 : 0; group.userData.exitEnabled = enabled;
    },
    update(dt) {
      doorOpen += (doorTarget - doorOpen) * (1 - Math.exp(-dt / 0.3));
      pivot.rotation.y = Math.PI / 2 * doorOpen;
    },
  };
}
