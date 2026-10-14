// 탈출문(EXIT) 3D 모델. 서버가 준 중심·반경을 그대로 쓰고, yaw 는 문 그림에만 적용한다.

import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { toWorld, yawToRotY } from './quarterProjection.js';
import { createExitCelebration } from './exitCelebration.js';

// Exact server center/radius; yaw rotates door artwork only, never the ring.
// 문 폭은 탈출존 반경에서 정한다. 원이 통로에 맞으면 문도 벽에 걸치지 않는다.
const POST = 0.045;                         // 기둥 굵기 (m)
export const EXIT_CLEAR_DEFAULTS = Object.freeze({ fadeDuration: 1.5, opacity: 0.2 });
export function createExitModel(gate, theme, { clearSettings = {}, celebrationSettings = {} } = {}) {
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
  // These materials belong exclusively to this exit. The EXIT lettering is
  // part of the sprite texture, so its entire surface fades with the sign.
  const fadeMaterials = [material, door.material, label.material];
  const originals = fadeMaterials.map(value => ({ opacity: value.opacity,
    transparent: value.transparent, depthWrite: value.depthWrite }));
  const fadeObjects = [...frame.children.filter(value => value.isMesh), door, label];
  const objectOriginals = fadeObjects.map(value => ({ renderOrder: value.renderOrder, castShadow: value.castShadow }));
  const settings = { ...EXIT_CLEAR_DEFAULTS, ...clearSettings };
  settings.fadeDuration = Number.isFinite(settings.fadeDuration) && settings.fadeDuration > 0
    ? settings.fadeDuration : EXIT_CLEAR_DEFAULTS.fadeDuration;
  settings.opacity = Number.isFinite(settings.opacity)
    ? THREE.MathUtils.clamp(settings.opacity, 0, 1) : EXIT_CLEAR_DEFAULTS.opacity;
  const celebration = createExitCelebration({ halfWidth: half + POST / 2, settings: celebrationSettings });
  frame.add(celebration.group);
  let clearInitialized = false, clearRound, clearStamp, fading = false, fadeTime = 0, fadeFrom = [];
  function makeTransparent() {
    for (const value of fadeMaterials) {
      value.transparent = true; value.depthWrite = false; value.needsUpdate = true;
    }
    // Draw the faded art before transparent characters and the celebration;
    // depth testing still respects opaque Pumpkin and the environment.
    for (const object of fadeObjects) { object.renderOrder = -1; object.castShadow = false; }
  }
  function applyFade() {
    const t = Math.min(1, fadeTime / settings.fadeDuration), eased = t * t * (3 - 2 * t);
    fadeMaterials.forEach((value, index) => { value.opacity = THREE.MathUtils.lerp(fadeFrom[index], settings.opacity, eased); });
    fading = t < 1;
    group.userData.clearPhase = fading ? 'fading' : 'complete';
  }
  function restore() {
    fading = false; fadeTime = 0; clearStamp = undefined; celebration.reset();
    fadeMaterials.forEach((value, index) => { Object.assign(value, originals[index]); value.needsUpdate = true; });
    fadeObjects.forEach((value, index) => Object.assign(value, objectOriginals[index]));
    group.userData.clearPhase = 'idle';
  }
  restore();
  let doorOpen = 0, doorTarget = 0;
  return {
    group, frame, pivot, door, label, fadeMaterials, celebration, clearSettings: settings,
    get visuallyActive() { return fading || celebration.active; },
    get clearComplete() { return clearInitialized && clearStamp !== undefined && !fading && !celebration.active; },
    get clearRound() { return clearRound; },
    syncClear(presentation, now = performance.now()) {
      if (!presentation) return;
      const first = !clearInitialized, changed = clearRound !== presentation.round;
      if (first || changed) { restore(); clearRound = presentation.round; }
      clearInitialized = true;
      if (!presentation.cleared) return;
      const stamp = presentation.startedAt;
      if (!first && !changed && clearStamp === stamp) return;
      clearStamp = stamp;
      makeTransparent();
      fadeFrom = fadeMaterials.map(value => value.opacity);
      if (first || stamp == null) {
        // Mount/recovery of an ended round only restores its persistent art.
        fadeTime = settings.fadeDuration; celebration.reset();
      } else {
        fadeTime = Math.max(0, (now - stamp) / 1000);
        celebration.start(fadeTime);
      }
      applyFade();
    },
    updateVisuals(dt) {
      const delta = Number.isFinite(dt) ? Math.max(0, dt) : 0;
      if (fading) { fadeTime += delta; applyFade(); }
      celebration.update(delta);
    },
    dispose() { restore(); celebration.dispose(); clearInitialized = false; },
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
