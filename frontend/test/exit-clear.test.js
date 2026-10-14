import assert from 'node:assert/strict';
import test from 'node:test';
import * as THREE from 'three';
import { createExitModel, EXIT_CLEAR_DEFAULTS } from '../src/game/exitModel.js';
import { getLevelTheme } from '../src/game/levelThemes.js';
import { disposeScene } from '../src/game/sceneResources.js';

const context = new Proxy({}, {
  get(target, key) { return target[key] ?? (() => ({ addColorStop() {} })); },
});
globalThis.document = { createElement: () => ({ getContext: () => context }) };

function fixture(t, options = {}, gateOverrides = {}) {
  const gate = { x: 2, y: -3, yaw: 0, zoneR: 0.25, ...gateOverrides };
  const model = createExitModel(gate, getLevelTheme(1), options);
  t.after(() => { model.dispose(); disposeScene(model.group); });
  return { model, gate };
}

function close(actual, expected, message = '') {
  assert.ok(Math.abs(actual - expected) < 1e-8, `${message}: ${actual} vs ${expected}`);
}

function baseline(model, round = 'r') {
  model.syncClear({ round, cleared: false, startedAt: null }, 0);
}

function start(model, round = 'r', stamp = 0, now = stamp) {
  model.syncClear({ round, cleared: true, startedAt: stamp }, now);
}

function resources(root) {
  const owned = new Set();
  root.traverse(object => {
    if (object.geometry) owned.add(object.geometry);
    for (const material of [].concat(object.material ?? [])) {
      owned.add(material);
      for (const value of Object.values(material)) if (value?.isTexture) owned.add(value);
    }
  });
  return owned;
}

test('frame, door and the complete EXIT sign fade from their current opacity and persist at 0.2', t => {
  const { model } = fixture(t);
  assert.deepEqual(model.clearSettings, EXIT_CLEAR_DEFAULTS);
  assert.deepEqual(model.fadeMaterials.map(material => material.opacity), [1, 0.7, 1]);
  assert.ok(model.fadeMaterials.includes(model.door.material));
  assert.ok(model.fadeMaterials.includes(model.label.material));
  assert.ok(model.label.material.map?.isCanvasTexture, 'lettering and sign share the faded sprite surface');
  baseline(model);
  const before = [0.83, 0.44, 0.72];
  model.fadeMaterials.forEach((material, index) => { material.opacity = before[index]; });
  start(model);
  assert.equal(model.visuallyActive, true, 'startedAt zero is a live visual timeline');
  model.fadeMaterials.forEach((material, index) => close(material.opacity, before[index], 'fade begins at current opacity'));
  model.updateVisuals(0.75);
  model.fadeMaterials.forEach((material, index) => close(material.opacity, (before[index] + 0.2) / 2, 'smooth midpoint'));
  model.updateVisuals(0.75);
  model.fadeMaterials.forEach(material => close(material.opacity, 0.2, 'completed fade'));
  assert.equal(model.group.userData.clearPhase, 'complete');
  model.updateVisuals(10);
  model.fadeMaterials.forEach(material => close(material.opacity, 0.2, 'persistent completed exit'));
  assert.equal(model.visuallyActive, false);
});

test('fade duration depends on elapsed seconds rather than frame count, and settings are adjustable', t => {
  const { model: manyFrames } = fixture(t);
  const { model: fewFrames } = fixture(t);
  for (const model of [manyFrames, fewFrames]) { baseline(model); start(model); }
  for (let frame = 0; frame < 45; frame++) manyFrames.updateVisuals(1 / 60);
  fewFrames.updateVisuals(0.5); fewFrames.updateVisuals(0.25);
  manyFrames.fadeMaterials.forEach((material, index) => close(material.opacity, fewFrames.fadeMaterials[index].opacity));
  for (const name of ['exit-fireworks-and-sparkles', 'exit-clear-confetti', 'exit-clear-ribbons']) {
    const a = manyFrames.celebration.group.getObjectByName(name);
    const b = fewFrames.celebration.group.getObjectByName(name);
    const aValues = a.isPoints ? a.geometry.attributes.position.array : a.instanceMatrix.array;
    const bValues = b.isPoints ? b.geometry.attributes.position.array : b.instanceMatrix.array;
    aValues.forEach((value, index) => close(value, bValues[index], `${name} elapsed-time positions`));
  }
  const { model: configured } = fixture(t, { clearSettings: { fadeDuration: 2, opacity: 0.35 } });
  baseline(configured); start(configured); configured.updateVisuals(2);
  configured.fadeMaterials.forEach(material => close(material.opacity, 0.35));
});

test('clear transparency is isolated to this exit and leaves all artwork transforms and zone geometry unchanged', t => {
  const { model } = fixture(t, {}, { yaw: 1.2 });
  const { model: other } = fixture(t);
  const staticObjects = [];
  model.group.traverse(object => {
    if (object === model.celebration.group || object.parent === model.celebration.group) return;
    if (object.isMesh || object === model.frame || object === model.label || object === model.pivot) {
      staticObjects.push({ object, position: object.position.toArray(), rotation: object.rotation.toArray(), scale: object.scale.toArray() });
    }
  });
  const zone = model.group.children.find(child => child !== model.frame && child !== model.label);
  const zoneGeometry = zone.children.map(mesh => Array.from(mesh.geometry.attributes.position.array));
  baseline(model); start(model); model.updateVisuals(1.5);
  for (const material of model.fadeMaterials) {
    assert.equal(material.transparent, true);
    assert.equal(material.depthWrite, false, 'faded art cannot write depth over Pumpkin or particles');
    assert.ok(!other.fadeMaterials.includes(material), 'each exit owns its fading materials');
  }
  assert.deepEqual(other.fadeMaterials.map(material => material.opacity), [1, 0.7, 1]);
  for (const saved of staticObjects) {
    assert.deepEqual(saved.object.position.toArray(), saved.position);
    assert.deepEqual(saved.object.rotation.toArray(), saved.rotation);
    assert.deepEqual(saved.object.scale.toArray(), saved.scale);
  }
  zone.children.forEach((mesh, index) => assert.deepEqual(Array.from(mesh.geometry.attributes.position.array), zoneGeometry[index]));
  assert.equal(model.door.renderOrder, -1);
  assert.equal(model.label.renderOrder, -1);
  model.frame.children.filter(child => child.isMesh).forEach(mesh => assert.equal(mesh.renderOrder, -1));
});

test('repeat clear notifications do not restart visuals and recovery completes without replaying particles', t => {
  const { model } = fixture(t);
  baseline(model); start(model);
  model.updateVisuals(0.5);
  const opacity = model.fadeMaterials.map(material => material.opacity);
  const elapsed = model.celebration.group.userData.elapsedSeconds;
  start(model, 'r', 0, 100000);
  assert.deepEqual(model.fadeMaterials.map(material => material.opacity), opacity);
  close(model.celebration.group.userData.elapsedSeconds, elapsed);
  assert.equal(model.celebration.group.userData.playCount, 1);
  model.syncClear({ round: 'r', cleared: true, startedAt: null }, 100000);
  model.fadeMaterials.forEach(material => close(material.opacity, 0.2));
  assert.equal(model.celebration.active, false);
  assert.equal(model.celebration.group.visible, false);
  assert.equal(model.visuallyActive, false);
  start(model, 'r', null, 100001);
  assert.equal(model.celebration.active, false);
});

test('mounting an already cleared round applies only its completed appearance', t => {
  for (const startedAt of [null, 100]) {
    const { model } = fixture(t);
    start(model, 'finished', startedAt, 200);
    assert.equal(model.visuallyActive, false);
    assert.equal(model.celebration.active, false);
    assert.equal(model.celebration.group.userData.playCount, 0);
    model.fadeMaterials.forEach(material => close(material.opacity, 0.2));
    start(model, 'finished', startedAt, 2000);
    assert.equal(model.celebration.group.userData.playCount, 0);
  }
});

test('new-round reset cancels the old timeline and restores original opacity, depth and shadow settings', t => {
  const { model } = fixture(t);
  const originals = model.fadeMaterials.map(material => ({ opacity: material.opacity, transparent: material.transparent, depthWrite: material.depthWrite }));
  const doorOrder = model.door.renderOrder;
  const posts = model.frame.children.filter(child => child.isMesh);
  const shadows = posts.map(mesh => mesh.castShadow);
  baseline(model); start(model); model.updateVisuals(0.6);
  baseline(model, 'next');
  assert.equal(model.visuallyActive, false);
  assert.equal(model.group.userData.clearPhase, 'idle');
  assert.equal(model.celebration.group.userData.playCount, 0);
  model.updateVisuals(10);
  model.fadeMaterials.forEach((material, index) => {
    for (const [field, value] of Object.entries(originals[index])) assert.equal(material[field], value);
  });
  assert.equal(model.door.renderOrder, doorOrder);
  posts.forEach((post, index) => assert.equal(post.castShadow, shadows[index]));
  start(model, 'next', 2000);
  assert.equal(model.celebration.group.userData.playCount, 1);
});

test('both fireworks originate beside the yaw-rotated exit and confetti appears overhead', t => {
  for (const yaw of [0, Math.PI / 2, -0.75]) {
    const { model, gate } = fixture(t, {}, { yaw });
    baseline(model); start(model);
    model.group.updateMatrixWorld(true);
    const anchors = model.celebration.group.userData.sideAnchors;
    assert.equal(anchors.length, 2);
    const offset = gate.zoneR + model.celebration.settings.sideMargin;
    close(anchors[0].z, -offset); close(anchors[1].z, offset);
    const origin = model.frame.getWorldPosition(new THREE.Vector3());
    const worlds = anchors.map(anchor => model.frame.localToWorld(new THREE.Vector3(anchor.x, anchor.y, anchor.z)));
    const sideways = new THREE.Vector3(0, 0, 1).applyAxisAngle(new THREE.Vector3(0, 1, 0), yaw);
    const left = worlds[0].clone().sub(origin), right = worlds[1].clone().sub(origin);
    close(left.dot(sideways), -offset); close(right.dot(sideways), offset);
    close(worlds[0].y, worlds[1].y, 'simultaneous bilateral ground launches');
    model.updateVisuals(0.2);
    const points = model.celebration.group.getObjectByName('exit-fireworks-and-sparkles');
    const positions = points.geometry.attributes.position;
    const opacity = points.geometry.attributes.particleOpacity;
    const rising = [-1, 1].map(side => {
      const heights = [];
      for (let index = 0; index < opacity.count; index++) {
        if (opacity.getX(index) > 0.01 && positions.getZ(index) * side > gate.zoneR) {
          heights.push(positions.getY(index));
        }
      }
      return heights.sort((a, b) => a - b);
    });
    assert.ok(rising.every(side => side.length > 0 && Math.max(...side) > 0.3), 'actual particles rise above both side launchers');
    assert.deepEqual(rising[0], rising[1], 'both sides share the same launch timeline');
    model.updateVisuals(0.3);
    assert.ok(model.celebration.group.userData.visibleParticleCount > 0, 'rising/burst particles are present');
    assert.ok(model.celebration.group.userData.visibleConfettiCount > 0, 'overhead confetti and ribbons are present');
    for (const name of ['exit-clear-confetti', 'exit-clear-ribbons']) {
      const mesh = model.celebration.group.getObjectByName(name);
      const alpha = mesh.geometry.attributes.fragmentOpacity;
      const matrix = new THREE.Matrix4();
      let visible = 0;
      for (let index = 0; index < mesh.count; index++) {
        if (alpha.getX(index) <= 0.01) continue;
        mesh.getMatrixAt(index, matrix);
        assert.ok(matrix.elements[13] >= model.celebration.settings.confettiHeight, `${name} fans out above the exit`);
        visible++;
      }
      assert.ok(visible > 0, `${name} has visible rendered instances`);
    }
    model.updateVisuals(2.5);
    assert.equal(model.celebration.active, false);
    assert.equal(model.celebration.group.visible, false);
  }
});

test('particle resources are reused across frames and disposed once when the scene is removed', () => {
  const model = createExitModel({ x: 0, y: 0, yaw: 0, zoneR: 0.25 }, getLevelTheme(1));
  const owned = resources(model.group), particles = resources(model.celebration.group);
  const disposals = new Map([...owned].map(resource => [resource, 0]));
  for (const resource of owned) resource.addEventListener('dispose', () => disposals.set(resource, disposals.get(resource) + 1));
  baseline(model); start(model);
  for (let frame = 0; frame < 180; frame++) model.updateVisuals(1 / 60);
  assert.deepEqual(resources(model.group), owned, 'render frames never create new geometries, materials or textures');
  assert.equal(model.celebration.active, false);
  model.dispose();
  assert.equal(model.celebration.group.parent, null);
  for (const resource of particles) assert.equal(disposals.get(resource), 1, 'celebration resource is released by its owner');
  disposeScene(model.group);
  for (const resource of owned) assert.equal(disposals.get(resource), 1, 'scene cleanup releases every resource exactly once');
  model.updateVisuals(5);
  assert.equal(model.visuallyActive, false);
});
