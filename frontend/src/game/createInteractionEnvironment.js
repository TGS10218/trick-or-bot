import * as THREE from 'three';
import { createTreatHouseModel, createWatcherModel } from './interactionModels.js';
import { toWorld, yawToRotY } from './quarterProjection.js';

// Design only. Anchors and visual dimensions come from layout.art_zones via the
// session API; no collision, detection, dwell, reward or game state lives here.
export function createInteractionEnvironment(session, theme, { labels = true } = {}) {
  const group = new THREE.Group(); group.name = 'level-interaction-art';
  const markers = new THREE.Group(); markers.name = 'zone-coordinate-markers';
  const treats = new Map(), webcams = new Map(), exclusions = [];
  const reserve = object => {
    const box = new THREE.Box3().setFromObject(object);
    exclusions.push({ minX: box.min.x - .12, maxX: box.max.x + .12,
      minZ: box.min.z - .12, maxZ: box.max.z + .12 });
  };
  const marker = (zone, color, label) => {
    const root = new THREE.Group(); root.position.copy(toWorld(zone.position.x, zone.position.y));
    const points = [new THREE.Vector3(-.09, .04, 0), new THREE.Vector3(.09, .04, 0),
      new THREE.Vector3(0, .04, -.09), new THREE.Vector3(0, .04, .09)];
    root.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(points),
      new THREE.LineBasicMaterial({ color, depthTest: false })));
    if (labels && typeof document !== 'undefined') {
      const canvas = document.createElement('canvas'); canvas.width = 640; canvas.height = 112;
      const context = canvas.getContext('2d');
      context.fillStyle = '#111322e8'; context.fillRect(0, 0, 640, 112);
      context.fillStyle = color; context.textAlign = 'center'; context.font = 'bold 28px sans-serif';
      context.fillText(label, 320, 41); context.font = '25px monospace';
      context.fillText(`map (${zone.position.x.toFixed(3)}, ${zone.position.y.toFixed(3)})`, 320, 83);
      const texture = new THREE.CanvasTexture(canvas);
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, depthTest: false }));
      sprite.position.set(0, .82, 0); sprite.scale.set(1.15, .20, 1); sprite.renderOrder = 20;
      root.add(sprite);
    }
    root.name = `coordinate-${zone.id}`; markers.add(root);
  };
  for (const zone of session.artZones?.treat ?? []) {
    const model = createTreatHouseModel({ themeLevel: theme.id, padRadius: zone.radius_m,
      appearance: theme.interactions?.treat });
    model.group.position.copy(toWorld(zone.position.x, zone.position.y));
    model.group.userData.zoneId = zone.id;
    group.add(model.group); treats.set(zone.id, model); reserve(model.group);
    marker(zone, '#83cdff', 'TREAT PAD');
  }
  for (const zone of session.artZones?.webcam ?? []) {
    const model = createWatcherModel({ themeLevel: theme.id, fanRadius: zone.range_m,
      fanAngleRad: zone.fov_rad, appearance: theme.interactions?.watcher });
    model.group.position.copy(toWorld(zone.position.x, zone.position.y));
    // Local front is +Z; use the same map yaw convention as the robots.
    model.group.rotation.y = Math.PI / 2 + yawToRotY(zone.yaw_rad);
    model.group.userData.zoneId = zone.id;
    group.add(model.group); webcams.set(zone.id, model); reserve(model.group);
    marker(zone, '#ffab9f', 'WEBCAM ANCHOR');
  }
  markers.visible = false; group.add(markers);
  function setPreviewState(state, debug = false) {
    const treatStates = new Map((state?.treat ?? []).map(item => [item.id, item]));
    const webcamStates = new Map((state?.webcam ?? []).map(item => [item.id, item]));
    for (const [id, model] of treats) model.setVisualState({ stage: treatStates.get(id)?.stage ?? 0 });
    for (const [id, model] of webcams) model.setVisualState({ detected: webcamStates.get(id)?.detected === true });
    markers.visible = debug;
  }
  return { group, treats, webcams, markers, exclusions, setPreviewState };
}
