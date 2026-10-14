// 사탕 바닥 빛과 반짝임 효과를 만드는 팩토리. 사탕을 먹으면 모델과 함께 숨는다.

import * as THREE from 'three';

// Scene-local shared resources; all effects live under the candy's ID holder,
// so collection hides the GLB, floor glow and sparkles together.
export function createCandyEffectsFactory() {
  const canvas = document.createElement('canvas'); canvas.width = canvas.height = 128;
  const context = canvas.getContext('2d');
  const gradient = context.createRadialGradient(64, 64, 4, 64, 64, 64);
  gradient.addColorStop(0, 'rgba(255,226,137,0.8)');
  gradient.addColorStop(0.48, 'rgba(255,159,44,0.18)');
  gradient.addColorStop(1, 'rgba(255,139,24,0)');
  context.fillStyle = gradient; context.fillRect(0, 0, 128, 128);
  const texture = new THREE.CanvasTexture(canvas); texture.colorSpace = THREE.SRGBColorSpace;
  const material = new THREE.MeshBasicMaterial({ map: texture, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending });
  const geometry = new THREE.PlaneGeometry(0.46, 0.46);
  const sparkGeometry = new THREE.BufferGeometry();
  const points = [];
  for (let i = 0; i < 12; i++) {
    const a = i * 2.39996;
    points.push(Math.cos(a) * 0.105, 0.02 + (i % 5) * 0.03, Math.sin(a) * 0.105);
  }
  sparkGeometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
  const sparkMaterial = new THREE.PointsMaterial({ color: 0xffe5a1, map: texture, size: 0.023, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending });
  return () => {
    const group = new THREE.Group();
    const halo = new THREE.Mesh(geometry, material); halo.rotation.x = -Math.PI / 2; halo.position.y = 0.008;
    group.add(halo, new THREE.Points(sparkGeometry, sparkMaterial));
    return group;
  };
}
