// 트릿 집·웹캠 파수꾼·아이템 모델을 서버 상태(획득·진행 단계)에 맞춰 보여 준다.
// 화면 표시만 하며 충돌·감지·보상 판정은 하지 않는다.

import * as THREE from 'three';
import { createTreatHouseModel, createWatcherModel, createHourglassModel, createCloakModel } from './interactionModels.js';
import { createTreatEventTracker } from './treatZone.js';
import { toWorld, yawToRotY } from './quarterProjection.js';

// Rendering adapter only. Common YAML/session anchors and authoritative state
// never become client-side collisions, detections, dwell timers or rewards.
export function createInteractionEnvironment(session, theme, { labels = true } = {}) {
  const group = new THREE.Group(); group.name = 'level-interaction-art';
  const markers = new THREE.Group(); markers.name = 'zone-coordinate-markers';
  const treats = new Map(), webcams = new Map(), items = new Map(), exclusions = [];
  const treatRules = new Map(), tracker = createTreatEventTracker();
  let lastRound;
  const reserve = object => {
    const box = new THREE.Box3().setFromObject(object);
    exclusions.push({ minX: box.min.x - .12, maxX: box.max.x + .12,
      minZ: box.min.z - .12, maxZ: box.max.z + .12 });
  };
  const line = (points, color, dashed = false) => {
    const material = dashed ? new THREE.LineDashedMaterial({ color, dashSize: .055, gapSize: .035, depthTest: false })
      : new THREE.LineBasicMaterial({ color, depthTest: false });
    const result = new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), material);
    result.computeLineDistances(); result.renderOrder = 19; return result;
  };
  const marker = (zone, color, label) => {
    const root = new THREE.Group(); root.position.copy(toWorld(zone.position.x, zone.position.y));
    root.add(line([new THREE.Vector3(-.09, .045, 0), new THREE.Vector3(.09, .045, 0)], color));
    root.add(line([new THREE.Vector3(0, .045, -.09), new THREE.Vector3(0, .045, .09)], color));
    if (labels && typeof document !== 'undefined') {
      const canvas = document.createElement('canvas'); canvas.width = 800; canvas.height = 140;
      const context = canvas.getContext('2d');
      context.fillStyle = '#111322e8'; context.fillRect(0, 0, 800, 140);
      context.fillStyle = color; context.textAlign = 'center'; context.font = 'bold 29px sans-serif';
      context.fillText(`${zone.id} · ${label}`, 400, 40); context.font = '26px monospace';
      context.fillText(`map (${zone.position.x.toFixed(3)}, ${zone.position.y.toFixed(3)})`, 400, 81);
      if (zone.fov_rad != null) context.fillText(`yaw ${(zone.yaw_rad * 180 / Math.PI).toFixed(1)}° · range ${zone.range_m}m`, 400, 119);
      const texture = new THREE.CanvasTexture(canvas);
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, depthTest: false }));
      sprite.position.set(0, .85, 0); sprite.scale.set(1.6, .28, 1); sprite.renderOrder = 20;
      root.add(sprite);
    }
    if (zone.fov_rad != null) {
      // Geometry is in the map floor plane: yaw ± full FOV / 2.
      for (const offset of [-zone.fov_rad / 2, 0, zone.fov_rad / 2]) {
        const yaw = zone.yaw_rad + offset;
        const ray = line([new THREE.Vector3(0, .046, 0),
          new THREE.Vector3(Math.cos(yaw) * zone.range_m, .046, -Math.sin(yaw) * zone.range_m)],
        offset === 0 ? '#fff5ba' : color, offset === 0);
        ray.name = offset === 0 ? 'fan-center-direction' : 'fan-boundary'; root.add(ray);
      }
    }
    root.name = `coordinate-${zone.id}`; markers.add(root);
  };
  for (const zone of session.artZones?.treat ?? []) {
    const model = createTreatHouseModel({ themeLevel: theme.id, padRadius: zone.radius_m,
      appearance: { ...theme.interactions?.treat, ...theme.interactions?.treatById?.[zone.id] } });
    model.group.position.copy(toWorld(zone.position.x, zone.position.y));
    model.group.userData.zoneId = zone.id;
    group.add(model.group); treats.set(zone.id, model); treatRules.set(zone.id, zone.rule_id ?? zone.id); reserve(model.group);
    marker(zone, '#83cdff', 'TREAT PAD');
  }
  for (const zone of session.artZones?.webcam ?? []) {
    const model = createWatcherModel({ themeLevel: theme.id, fanRadius: zone.range_m,
      fanAngleRad: zone.fov_rad, appearance: theme.interactions?.watcher });
    model.group.position.copy(toWorld(zone.position.x, zone.position.y));
    model.group.rotation.y = Math.PI / 2 + yawToRotY(zone.yaw_rad);
    model.group.userData.zoneId = zone.id;
    group.add(model.group); webcams.set(zone.id, model); reserve(model.group);
    marker(zone, '#ffab9f', `FOV ${(zone.fov_rad * 180 / Math.PI).toFixed(0)}°`);
  }
  for (const item of session.items ?? []) {
    if (!['hourglass', 'cloak'].includes(item.kind) || item.enabled === false) continue;
    const model = item.kind === 'cloak' ? createCloakModel() : createHourglassModel();
    model.group.scale.setScalar(theme.interactions?.[item.kind]?.modelScale ?? .42);
    model.group.position.copy(toWorld(item.position.x, item.position.y));
    model.group.userData.itemId = item.id;
    model.group.userData.itemKind = item.kind;
    group.add(model.group); items.set(item.id, model);
    marker(item, item.kind === 'cloak' ? '#b4e8ff' : '#ffeab2', item.kind.toUpperCase());
  }
  markers.visible = false; group.add(markers);
  function setPreviewState(state, debug = false) {
    const treatStates = new Map((state?.treat ?? []).map(item => [item.id, item]));
    const webcamStates = new Map((state?.webcams ?? state?.webcam ?? []).map(item => [item.id, item]));
    const itemStates = new Map((state?.items ?? []).map(item => [item.id, item]));
    const completions = new Set(tracker.update(state).filter(event => event.completed).map(event => event.id));
    for (const [id, model] of treats) {
      const ruleId = treatRules.get(id), item = treatStates.get(ruleId) ?? treatStates.get(id);
      model.setVisualState({ stage: item?.stage ?? 0 });
      if (state?.round !== lastRound || !item?.stage) model.resetCelebration();
      if (theme.interactions?.treat?.celebration !== false && (completions.has(ruleId) || completions.has(id))) model.celebrate();
    }
    for (const [id, model] of webcams) model.setVisualState({ detected: webcamStates.get(id)?.detected === true });
    for (const [id, model] of items) model.setVisualState({ visible: itemStates.get(id)?.collected !== true });
    lastRound = state?.round; markers.visible = debug;
  }
  function update(dt) {
    for (const model of treats.values()) model.update(dt);
    for (const model of webcams.values()) model.update(dt);
  }
  return { group, treats, webcams, items, markers, exclusions, setPreviewState, update };
}
