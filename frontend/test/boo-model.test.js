// 부우 모델·애니메이션 클립 전환, 늦은 로딩, 장면 복제를 검사.

import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { clone } from 'three/addons/utils/SkeletonUtils.js';
import { BOO_URL, createBooModel } from '../src/game/booModel.js';
import { booStateFromHud } from '../src/game/booAnimation.js';

const close = (actual, expected, tolerance = 1e-7) =>
  assert.ok(Math.abs(actual - expected) < tolerance, `${actual} != ${expected}`);
const camera = new THREE.PerspectiveCamera();
camera.position.set(3, 5, 7);
camera.lookAt(0, 0, 0);

// Exercise the shipped geometry, skeleton and clips in Node. Only texture
// references are removed in memory because Node has no browser image decoder.
async function readModel() {
  const original = await readFile(new URL(`../public${BOO_URL}`, import.meta.url));
  const jsonLength = original.readUInt32LE(12);
  const json = JSON.parse(original.subarray(20, 20 + jsonLength));
  for (const material of json.materials ?? []) {
    delete material.normalTexture;
    delete material.occlusionTexture;
    delete material.emissiveTexture;
    if (material.pbrMetallicRoughness) {
      delete material.pbrMetallicRoughness.baseColorTexture;
      delete material.pbrMetallicRoughness.metallicRoughnessTexture;
    }
  }
  const encoded = Buffer.from(JSON.stringify(json));
  const padded = Buffer.alloc(Math.ceil(encoded.length / 4) * 4, 0x20);
  encoded.copy(padded);
  const binary = original.subarray(20 + jsonLength);
  const glb = Buffer.alloc(20 + padded.length + binary.length);
  original.copy(glb, 0, 0, 20);
  glb.writeUInt32LE(glb.length, 8);
  glb.writeUInt32LE(padded.length, 12);
  padded.copy(glb, 20);
  binary.copy(glb, 20 + padded.length);
  return new GLTFLoader().parseAsync(glb.buffer, '');
}

const source = await readModel();
const node = (model, name) => {
  const found = model.group.getObjectByName(name);
  assert.ok(found, `Missing model node ${name}`);
  return found;
};
const icons = (model, question, exclamation) => {
  assert.equal(node(model, 'Boo_Question_Icon').visible, question);
  assert.equal(node(model, 'Boo_Exclamation_Icon').visible, exclamation);
};
const advance = (model, seconds, renderCamera = camera) => {
  const frames = Math.ceil(seconds / .025);
  for (let i = 0; i < frames; i++) model.update(seconds / frames, renderCamera);
};
function loaded(t, initialState = 0) {
  const model = createBooModel();
  t.after(() => model.dispose());
  model.setState(initialState);
  model.setAsset(source);
  return model;
}

test('each received state loops its actual asset clip without restarting repeated messages', t => {
  const model = loaded(t);
  for (const [state, name] of [[0, 'IDLE'], [1, 'PATROL'], [2, 'SUSPECT'], [3, 'CHASE'], [4, 'SEARCH'], [0, 'IDLE']]) {
    model.setState(state);
    advance(model, .25);
    const { mixer, actions } = model.animation;
    const action = actions.get(name);
    let loops = 0;
    const onLoop = event => { if (event.action === action) loops++; };
    mixer.addEventListener('loop', onLoop);
    const previousTime = action.time;
    for (let i = 0; i < 8; i++) model.setState(state);
    close(action.time, previousTime);
    assert.equal(model.animation.clipName, name);
    advance(model, action.getClip().duration * 2.1);
    assert.ok(loops >= 2, `${name} did not continue looping`);
    assert.equal(action.isRunning(), true);
    assert.equal(model.animation.clipName, name);
    mixer.removeEventListener('loop', onLoop);
  }
});

test('rapid reversals keep only the newest icon and settle on the newest action', t => {
  const model = loaded(t);
  for (const state of [2, 4, 2, 3, 4, 2, 4]) {
    model.setState(state);
    icons(model, state === 4, state === 2);
    advance(model, .035);
    icons(model, state === 4, state === 2);
  }
  advance(model, .3);
  assert.equal(model.animation.clipName, 'SEARCH');
  const active = [...model.animation.actions].filter(([, action]) => action.isRunning() && action.getEffectiveWeight() > 1e-6);
  assert.deepEqual(active.map(([name]) => name), ['SEARCH']);
  close(active[0][1].getEffectiveWeight(), 1);
  for (const state of [0, 1, 3, null]) {
    model.setState(state);
    icons(model, false, false);
  }
});

test('late loading, invalid input and reset preserve gameplay visibility and pose', t => {
  const model = createBooModel();
  t.after(() => model.dispose());
  model.group.visible = false;
  model.group.position.set(7, .2, -4);
  model.group.rotation.y = 1.7;
  const position = model.group.position.clone(), rotation = model.group.quaternion.clone();
  model.setState(4);
  model.setAsset(source);
  assert.equal(model.animation.clipName, 'SEARCH');
  icons(model, true, false);
  for (const bad of [null, undefined, '0', '3', true, NaN, Infinity, -1, 5, {}, []]) {
    model.setState(2);
    model.setState(bad);
    assert.equal(model.animation.clipName, 'IDLE');
    icons(model, false, false);
  }
  model.setState(3);
  advance(model, .4);
  model.reset(0);
  assert.equal(model.animation.clipName, 'IDLE');
  close(model.animation.actions.get('IDLE').time, 0);
  icons(model, false, false);
  advance(model, .3);
  model.reset(2);
  assert.equal(model.animation.clipName, 'SUSPECT');
  close(model.animation.actions.get('SUSPECT').time, 0);
  icons(model, false, true);
  assert.equal(model.group.visible, false);
  assert.ok(model.group.position.equals(position));
  close(model.group.quaternion.angleTo(rotation), 0);
});

test('scene clones retain every skinned mesh with independent bones and animation', t => {
  const first = loaded(t, 3), second = loaded(t, 4);
  const originalPivot = source.scene.getObjectByName('Boo_VisualPivot').quaternion.clone();
  const meshes = [];
  first.group.traverse(object => { if (object.isSkinnedMesh) meshes.push(object); });
  assert.equal(meshes.length, 4);
  for (const mesh of meshes) {
    const other = node(second, mesh.name);
    const original = source.scene.getObjectByName(mesh.name);
    assert.notEqual(mesh.skeleton, other.skeleton);
    assert.notEqual(mesh.skeleton, original.skeleton);
    assert.equal(mesh.geometry, original.geometry);
    assert.equal(mesh.material, original.material);
    for (const bone of mesh.skeleton.bones) {
      assert.equal(first.group.getObjectByProperty('uuid', bone.uuid), bone);
      assert.notEqual(second.group.getObjectByName(bone.name), bone);
    }
  }
  const secondPivot = node(second, 'Boo_VisualPivot').quaternion.clone();
  advance(first, .27);
  close(node(second, 'Boo_VisualPivot').quaternion.angleTo(secondPivot), 0);
  close(source.scene.getObjectByName('Boo_VisualPivot').quaternion.angleTo(originalPivot), 0);
  assert.ok(node(first, 'Boo_VisualPivot').quaternion.angleTo(secondPivot) > .05);
  icons(first, false, false);
  icons(second, true, false);
});

test('billboard follows camera world rotation under transformed parents without steering Boo', t => {
  const model = loaded(t, 4);
  const scene = new THREE.Group(), cameraRig = new THREE.Group();
  const renderCamera = new THREE.PerspectiveCamera();
  cameraRig.add(renderCamera);
  scene.add(model.group, cameraRig);
  scene.rotation.set(.07, -.5, .11);
  cameraRig.rotation.set(.2, 1.1, -.1);
  renderCamera.rotation.set(-.8, .15, .04);
  const billboard = node(model, 'Boo_Status_Billboard');
  const question = node(model, 'Boo_Question_Icon');
  advance(model, .25, renderCamera);
  const iconPosition = question.position.clone(), iconScale = question.scale.clone(), iconRotation = question.quaternion.clone();
  const basePosition = billboard.position.clone(), baseScale = billboard.scale.clone();
  for (const heading of [0, Math.PI / 2, Math.PI, -Math.PI / 2]) {
    model.group.rotation.y = heading;
    const headingRotation = model.group.quaternion.clone();
    const faceRotation = node(model, 'Boo_VisualPivot').quaternion.clone();
    model.update(0, renderCamera);
    const expected = renderCamera.getWorldQuaternion(new THREE.Quaternion());
    const actual = billboard.getWorldQuaternion(new THREE.Quaternion());
    close(actual.angleTo(expected), 0);
    close(model.group.quaternion.angleTo(headingRotation), 0);
    close(node(model, 'Boo_VisualPivot').quaternion.angleTo(faceRotation), 0);
    assert.ok(billboard.position.equals(basePosition));
    assert.ok(billboard.scale.equals(baseScale));
    assert.ok(question.position.equals(iconPosition));
    assert.ok(question.scale.equals(iconScale));
    close(question.quaternion.angleTo(iconRotation), 0);
  }
});

test('body scale and floor correction match the previous asset and stay fixed across poses', t => {
  const model = loaded(t);
  const visual = node(model, 'Boo_plush_visual');
  // Measured from the previous static asset with its original whole-model
  // width normalization, +Z-to-+X correction and 0.05 floor clearance.
  close(visual.scale.x, .31040767818394405);
  close(visual.position.y, .03129109799420568);
  const scale = visual.scale.clone(), position = visual.position.clone();
  for (const state of [2, 4, 3, 0]) {
    model.setState(state);
    advance(model, .5);
    assert.ok(visual.scale.equals(scale));
    assert.ok(visual.position.equals(position));
  }
});

test('incomplete clips fail explicitly and missing icon nodes degrade once', t => {
  const invalid = createBooModel();
  t.after(() => invalid.dispose());
  invalid.group.visible = false;
  assert.throws(() => invalid.setAsset({ ...source, animations: source.animations.filter(clip => clip.name !== 'SEARCH') }), /Boo.*SEARCH/i);
  assert.equal(invalid.group.visible, false);
  assert.ok(invalid.group.getObjectByName('Boo_loading_fallback'));

  const scene = clone(source.scene);
  scene.getObjectByName('Boo_Question_Icon').removeFromParent();
  scene.getObjectByName('Boo_Exclamation_Icon').removeFromParent();
  const warnings = [];
  const warn = console.warn;
  console.warn = (...args) => warnings.push(args.join(' '));
  const degraded = createBooModel();
  t.after(() => degraded.dispose());
  try {
    degraded.setAsset({ ...source, scene });
    for (const state of [0, 2, 4, 3, 2, 4]) {
      degraded.setState(state);
      advance(degraded, .3);
    }
  } finally {
    console.warn = warn;
  }
  assert.equal(degraded.animation.iconsComplete, false);
  assert.equal(degraded.animation.clipName, 'SEARCH');
  assert.equal(degraded.animation.actions.get('SEARCH').isRunning(), true);
  assert.equal(warnings.length, 1, warnings.join('\n'));
  assert.match(warnings[0], /Boo.*icon/i);
});

test('disposing one clone stops its actions without disposing shared mesh resources', t => {
  const first = loaded(t, 3), second = loaded(t, 4);
  const body = node(first, 'Boo_scalloped_felt_ghost_body');
  let geometryDisposals = 0, materialDisposals = 0;
  const geometryListener = () => geometryDisposals++;
  const materialListener = () => materialDisposals++;
  body.geometry.addEventListener('dispose', geometryListener);
  body.material.addEventListener('dispose', materialListener);
  const oldAnimation = first.animation;
  const oldAction = oldAnimation.actions.get('CHASE');
  first.dispose();
  assert.equal(oldAction.isRunning(), false);
  const stoppedTime = oldAction.time;
  first.setState(2);
  first.update(.1, camera);
  close(oldAction.time, stoppedTime);
  assert.equal(geometryDisposals, 0);
  assert.equal(materialDisposals, 0);
  const secondAction = second.animation.actions.get('SEARCH');
  const before = secondAction.time;
  second.update(.1, camera);
  assert.ok(secondAction.time > before);
  body.geometry.removeEventListener('dispose', geometryListener);
  body.material.removeEventListener('dispose', materialListener);
});

test('HUD mapping honors only received lowercase strings and leaves unknown values missing', () => {
  for (const [value, state] of [['patrol', 1], ['suspect', 2], ['chase', 3], ['search', 4]]) {
    assert.equal(booStateFromHud(value), state);
  }
  for (const value of [null, undefined, 0, 3, 'IDLE', 'CHASE', '3', '', true, {}]) {
    assert.equal(booStateFromHud(value), null);
  }
});
