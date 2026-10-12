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
