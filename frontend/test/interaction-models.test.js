import assert from 'node:assert/strict';
import test from 'node:test';
import * as THREE from 'three';
import {
  createTreatHouseModel, createWatcherModel, createHourglassModel,
  createCloakModel, disposeArtObject,
} from '../src/game/interactionModels.js';

test('all five house skins have exactly three lamps and show only explicit visual stages', () => {
  for (let themeLevel = 1; themeLevel <= 5; themeLevel++) {
    const model = createTreatHouseModel({ themeLevel });
    try {
      assert.equal(model.lamps.length, 3, `theme ${themeLevel}`);
      assert.equal(new Set(model.lamps.map(lamp => lamp.material)).size, 3);
      const order = [0, 1, 2, 3, 0, 3, 1];
      for (const stage of order) {
        model.setVisualState({ stage });
        assert.deepEqual(model.lamps.map(lamp => lamp.material.emissiveIntensity > 0),
          [stage >= 1, stage >= 2, stage >= 3]);
        assert.equal(model.window.material.emissiveIntensity > 0, stage === 3);
      }
      model.setVisualState({ stage: 3, enabled: false });
      assert.equal(model.pad.visible, false);
      assert.ok(model.lamps.every(lamp => lamp.material.emissiveIntensity === 0));
      assert.equal(model.window.material.emissiveIntensity, 0);
      model.setVisualState();
      assert.equal(model.pad.visible, true);
      assert.ok(model.lamps.every(lamp => lamp.material.emissiveIntensity === 0));
    } finally { disposeArtObject(model.group); }
  }
});

test('pad remains the local origin independently of house artwork and visual stage', () => {
  const model = createTreatHouseModel({ themeLevel: 4 });
  try {
    assert.deepEqual(model.pad.position.toArray(), [0, 0, 0]);
    assert.notDeepEqual(model.house.position.toArray(), model.pad.position.toArray());
    // A later adapter can set the parent transform from verified configuration.
    // Changing appearance must not shift that transform or the pad anchor.
    model.group.position.set(7, 0, -9);
    model.group.rotation.y = 0.72;
    model.group.updateMatrixWorld(true);
    const before = model.pad.getWorldPosition(new THREE.Vector3());
    for (const stage of [1, 2, 3, 0]) {
      model.setVisualState({ stage });
      model.group.updateMatrixWorld(true);
      assert.deepEqual(model.pad.getWorldPosition(new THREE.Vector3()).toArray(), before.toArray());
    }
  } finally { disposeArtObject(model.group); }
});

test('watcher requires explicit visual fan dimensions and does not infer detection from a position', () => {
  assert.throws(() => createWatcherModel(), TypeError);
  assert.throws(() => createWatcherModel({ fanRadius: 2 }), TypeError);
  assert.throws(() => createWatcherModel({ fanRadius: -1, fanAngleRad: Math.PI }), TypeError);
  assert.throws(() => createWatcherModel({ fanRadius: 2, fanAngleRad: 8 }), TypeError);
  const watcher = createWatcherModel({ fanRadius: 1.25, fanAngleRad: Math.PI / 2 });
  try {
    const before = Array.from(watcher.fan.geometry.attributes.position.array);
    watcher.setVisualState({ detected: true });
    const alertColor = watcher.fan.material.color.getHex();
    assert.equal(alertColor, 0xff604c);
    assert.deepEqual(Array.from(watcher.fan.geometry.attributes.position.array), before);
    // Only the declared visual state is read. No game-state/API fields required.
    const explicitVisualState = new Proxy({ detected: false, visible: true }, {
      get(target, field) {
        assert.ok(['detected', 'visible'].includes(field), `unexpected state field ${String(field)}`);
        return target[field];
      },
    });
    watcher.setVisualState(explicitVisualState);
    assert.notEqual(watcher.fan.material.color.getHex(), alertColor);
    assert.deepEqual(watcher.group.position.toArray(), [0, 0, 0]);
  } finally { disposeArtObject(watcher.group); }
});

test('item visibility is explicit and requires no pickup, timer, or candy-list data', () => {
  for (const create of [createHourglassModel, createCloakModel]) {
    const item = create();
    try {
      assert.deepEqual(item.group.position.toArray(), [0, 0, 0]);
      for (const visible of [false, true, false]) {
        const state = new Proxy({ visible }, {
          get(target, field) {
            assert.equal(field, 'visible');
            return target[field];
          },
        });
        item.setVisualState(state);
        assert.equal(item.group.visible, visible);
      }
    } finally { disposeArtObject(item.group); }
  }
});

test('shared art geometry, materials and felt texture are each disposed once', () => {
  const house = createTreatHouseModel({ themeLevel: 5 });
  const resources = new Set();
  house.group.traverse(node => {
    if (node.geometry) resources.add(node.geometry);
    for (const material of [].concat(node.material ?? [])) {
      resources.add(material);
      for (const value of Object.values(material)) if (value?.isTexture) resources.add(value);
    }
  });
  assert.ok(resources.size > 0);
  const counts = new Map();
  for (const resource of resources) resource.addEventListener('dispose', () => {
    counts.set(resource, (counts.get(resource) ?? 0) + 1);
  });
  disposeArtObject(house.group);
  assert.equal(counts.size, resources.size);
  assert.ok([...counts.values()].every(count => count === 1));
});

test('configured pad radius stays exact while east-side house and south fence keep the approach open', () => {
  const radius = 0.3;
  const model = createTreatHouseModel({
    themeLevel: 2,
    padRadius: radius,
    appearance: {
      houseOffset: [0.63, 0], houseYawRad: -Math.PI / 2, houseScale: 0.6,
      fence: { minX: -0.35, maxX: 0.97, z: 0.38, height: 0.12 },
    },
  });
  try {
    model.group.updateMatrixWorld(true);
    const fill = model.pad.getObjectByName('authoritative-treat-pad');
    assert.equal(fill.geometry.parameters.radius, radius);
    assert.deepEqual(model.pad.position.toArray(), [0, 0, 0]);
    const houseBox = new THREE.Box3().setFromObject(model.house);
    const fenceBox = new THREE.Box3().setFromObject(model.fence);
    assert.ok(houseBox.min.x > radius, 'building leaves the whole pad clear');
    assert.ok(fenceBox.min.z > radius, 'low fence stays south of the pad');
    assert.ok(fenceBox.max.y <= 0.121, 'fence stays below the player body');
    const facing = new THREE.Vector3(0, 0, 1).applyQuaternion(model.house.quaternion);
    assert.ok(facing.x < -0.999, 'house door faces west toward pad');
    assert.ok(Math.abs(facing.z) < 1e-6);
    const initialBounds = model.bounds.clone();
    for (const stage of [1, 2, 3, 0]) model.setVisualState({ stage });
    assert.ok(new THREE.Box3().setFromObject(model.group).equals(initialBounds));
    assert.throws(() => createTreatHouseModel({ padRadius: 0 }), TypeError);
    assert.throws(() => createTreatHouseModel({ appearance: { houseScale: -1 } }), TypeError);
  } finally { disposeArtObject(model.group); }
});

test('crow scaling cannot resize or move the supplied surveillance fan', () => {
  const radius = 1.7, angle = Math.PI / 3;
  const watcher = createWatcherModel({ themeLevel: 2, fanRadius: radius, fanAngleRad: angle, appearance: { modelScale: 0.65 } });
  try {
    assert.equal(watcher.figure.name, 'binocular-crow');
    assert.equal(watcher.bell.name, 'watcher-little-bell');
    assert.deepEqual(watcher.body.scale.toArray(), [0.65, 0.65, 0.65]);
    assert.deepEqual(watcher.fan.scale.toArray(), [1, 1, 1]);
    const positions = watcher.fan.geometry.attributes.position;
    assert.equal(positions.getX(0), 0);
    assert.equal(positions.getZ(0), 0);
    for (let i = 1; i < positions.count; i++) {
      assert.ok(Math.abs(Math.hypot(positions.getX(i), positions.getZ(i)) - radius) < 1e-6);
    }
    assert.ok(Math.abs(Math.atan2(positions.getX(1), positions.getZ(1)) + angle / 2) < 1e-6);
    assert.ok(Math.abs(Math.atan2(positions.getX(positions.count - 1), positions.getZ(positions.count - 1)) - angle / 2) < 1e-6);
    // Existing world conversion: map X => world X, map Y => minus world Z.
    const yawMap = -0.62;
    watcher.group.rotation.y = Math.PI / 2 + yawMap;
    const centreDirection = new THREE.Vector3(0, 0, 1).applyQuaternion(watcher.group.quaternion);
    assert.ok(Math.abs(centreDirection.x - Math.cos(yawMap)) < 1e-6);
    assert.ok(Math.abs(centreDirection.z + Math.sin(yawMap)) < 1e-6);
    watcher.setVisualState({ detected: true });
    assert.notEqual(watcher.bell.rotation.z, 0);
    watcher.setVisualState({ detected: false });
    assert.equal(watcher.fan.material.color.getHex(), 0xef786a, 'idle fan remains coral');
    assert.equal(watcher.bell.rotation.z, 0);
    assert.deepEqual(watcher.group.position.toArray(), [0, 0, 0]);
    assert.throws(() => createWatcherModel({ fanRadius: radius, fanAngleRad: angle, appearance: { modelScale: 0 } }), TypeError);
  } finally { disposeArtObject(watcher.group); }
});
