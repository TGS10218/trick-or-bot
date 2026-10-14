// 펌킨 GLB 클립 7종과 대기·걷기·획득·피격 전환 규칙을 검사.

import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { PumpkinAnimationController, PUMPKIN_EVENT } from '../src/game/PumpkinAnimationController.js';
import { PUMPKIN_URL, createPumpkinModel } from '../src/game/pumpkinModel.js';
import { createPumpkinCloak } from '../src/game/pumpkinCloak.js';
import { createPumpkinCry } from '../src/game/pumpkinCry.js';

const close = (actual, expected, tolerance = 1e-7) =>
  assert.ok(Math.abs(actual - expected) < tolerance, `${actual} != ${expected}`);

// Keep the actual shipped hierarchy, geometry, morph targets and every clip.
// Only texture references are removed in memory: Node lacks an image decoder.
async function readModel() {
  const original = await readFile(new URL(`../public${PUMPKIN_URL}`, import.meta.url));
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
function loaded(t, options) {
  const root = source.scene.clone(true);
  const animation = new PumpkinAnimationController({ ...source, scene: root }, options);
  t.after(() => animation.dispose());
  return animation;
}
function advance(animation, seconds) {
  const frames = Math.ceil(seconds / .025);
  for (let i = 0; i < frames; i++) animation.update(seconds / frames);
}
function node(animation, name) {
  const found = animation.root.getObjectByName(name);
  assert.ok(found, `Missing Pumpkin node ${name}`);
  return found;
}
function snapshot(root) {
  const result = [];
  root.traverse(object => result.push({
    name: object.name,
    position: object.position.toArray(),
    quaternion: object.quaternion.toArray(),
    scale: object.scale.toArray(),
    morphs: object.morphTargetInfluences?.slice(),
  }));
  return result;
}

test('result crying moves arms vertically and slides the hat once without accumulating offsets', t => {
  const animation = loaded(t, { fadeSeconds: 0 });
  animation.handleEvent(PUMPKIN_EVENT.FAILED);
  const sample = createPumpkinCry({ ...source, scene: animation.root }, animation);
  const arms = ['Candy_arm', 'Free_arm'].map(name => node(animation, name));
  const hat = node(animation, 'Hat_follow');
  sample(0);
  const initial = arms.map(arm => ({ position: arm.position.clone(), rotation: arm.quaternion.clone() }));
  const hatStart = hat.position.clone();
  sample(.35);
  arms.forEach((arm, i) => assert.ok(arm.position.y > initial[i].position.y));
  for (const time of [1.2, 2.6, 3.2, 120]) {
    sample(time);
    arms.forEach((arm, i) => {
      close(arm.position.x, initial[i].position.x);
      close(arm.position.z, initial[i].position.z);
      assert.deepEqual(arm.quaternion.toArray(), initial[i].rotation.toArray());
    });
  }
  close(hat.position.x - hatStart.x, 1.12);
  sample(3.2);
  const settled = snapshot(animation.root);
  sample(3.2);
  assert.deepEqual(snapshot(animation.root), settled);
});

test('shipped Pumpkin has seven compatible clips and retains original torso dimensions', () => {
  assert.deepEqual(source.animations.map(clip => clip.name), [
    'IDLE', 'WALK', 'ITEM_COLLECTED', 'CANDY_COLLECTED', 'HIT', 'CLEARED', 'FAILED',
  ]);
  source.scene.updateMatrixWorld(true);
  const body = source.scene.getObjectByName('Pumpkin_body');
  const width = new THREE.Box3().setFromObject(body).getSize(new THREE.Vector3()).x;
  close(width, .675682932138443);
  const root = source.scene.getObjectByName('Pumpkin_Witch');
  assert.deepEqual(root.scale.toArray(), [.25, .25, .25]);
  let skinned = 0, morphs = 0;
  source.scene.traverse(object => {
    if (object.isSkinnedMesh) skinned++;
    if (object.morphTargetInfluences) {
      morphs++;
      assert.deepEqual(object.morphTargetDictionary, { SMILE: 0, CHEER: 1, HURT: 2, SOB: 3 });
    }
  });
  assert.equal(skinned, 0);
  assert.equal(morphs, 10);
  for (const clip of source.animations) {
    assert.ok(clip.tracks.some(track => track.name.endsWith('.morphTargetInfluences')));
    assert.ok(clip.tracks.some(track => track.name === 'Tear_Left.scale'));
  }
});

test('IDLE and WALK loop without restarting repeated movement samples', t => {
  const animation = loaded(t);
  for (const [moving, name] of [[false, 'IDLE'], [true, 'WALK'], [false, 'IDLE']]) {
    animation.setMoving(moving);
    advance(animation, .23);
    const action = animation.actions.get(name);
    const before = action.time;
    for (let i = 0; i < 10; i++) animation.setMoving(moving);
    close(action.time, before);
    let loops = 0;
    const onLoop = event => { if (event.action === action) loops++; };
    animation.mixer.addEventListener('loop', onLoop);
    advance(animation, action.getClip().duration * 2.1);
    assert.ok(loops >= 2, `${name} failed to repeat`);
    assert.equal(animation.currentClip, name);
    assert.equal(action.isRunning(), true);
    animation.mixer.removeEventListener('loop', onLoop);
  }
});

test('each one-shot finishes once and returns to the latest movement state', t => {
  const animation = loaded(t);
  for (const [name, start] of [
    ['ITEM_COLLECTED', () => animation.playItemCollected()],
    ['CANDY_COLLECTED', () => animation.handleEvent(PUMPKIN_EVENT.CANDY_COLLECTED)],
    ['HIT', () => animation.handleEvent(PUMPKIN_EVENT.HIT)],
  ]) {
    for (const moving of [true, false]) {
      animation.reset({ moving: !moving });
      assert.equal(start(), true);
      advance(animation, .3);
      animation.setMoving(moving);
      assert.equal(animation.currentClip, name);
      const action = animation.actions.get(name);
      let finishes = 0;
      const onFinished = event => { if (event.action === action) finishes++; };
      animation.mixer.addEventListener('finished', onFinished);
      advance(animation, action.getClip().duration + .4);
      assert.equal(finishes, 1);
      assert.equal(animation.currentClip, moving ? 'WALK' : 'IDLE');
      assert.equal(action.isRunning(), false);
      animation.mixer.removeEventListener('finished', onFinished);
    }
  }
});

test('HIT interrupts pickups, rejects pickups while hurt and restarts for a fresh hit', t => {
  const animation = loaded(t);
  animation.playItemCollected();
  advance(animation, .3);
  animation.handleEvent(PUMPKIN_EVENT.CANDY_COLLECTED);
  advance(animation, .3);
  assert.equal(animation.handleEvent(PUMPKIN_EVENT.HIT), true);
  advance(animation, .4);
  const hit = animation.actions.get('HIT');
  const time = hit.time;
  assert.equal(animation.playItemCollected(), false);
  assert.equal(animation.handleEvent(PUMPKIN_EVENT.CANDY_COLLECTED), false);
  close(hit.time, time);
  assert.equal(animation.currentClip, 'HIT');
  assert.equal(animation.handleEvent(PUMPKIN_EVENT.HIT), true);
  close(hit.time, 0);
  advance(animation, hit.getClip().duration + .3);
  assert.equal(animation.currentClip, 'IDLE');
  assert.equal(animation.playItemCollected(), true);
});

test('finished events from interrupted, fading pickups do not interrupt the active hit', t => {
  const animation = loaded(t, { fadeSeconds: 3 });
  animation.playItemCollected();
  advance(animation, 1.65);
  animation.handleEvent(PUMPKIN_EVENT.HIT);
  advance(animation, .1);
  assert.equal(animation.actions.get('ITEM_COLLECTED').paused, true);
  assert.equal(animation.currentClip, 'HIT');
});

test('results loop and lock out all events until reset clears the result pose', t => {
  const animation = loaded(t);
  for (const [event, name] of [[PUMPKIN_EVENT.CLEARED, 'CLEARED'], [PUMPKIN_EVENT.FAILED, 'FAILED']]) {
    animation.reset();
    assert.equal(animation.handleEvent(event), true);
    advance(animation, .5);
    const action = animation.actions.get(name);
    const before = action.time;
    animation.setMoving(true);
    assert.equal(animation.playItemCollected(), false);
    for (const kind of Object.values(PUMPKIN_EVENT)) assert.equal(animation.handleEvent(kind), false);
    assert.equal(animation.currentClip, name);
    assert.equal(animation.terminalState, name);
    close(action.time, before);
    let loops = 0;
    const onLoop = event => { if (event.action === action) loops++; };
    animation.mixer.addEventListener('loop', onLoop);
    advance(animation, action.getClip().duration * 2.1);
    assert.ok(loops >= 2);
    animation.mixer.removeEventListener('loop', onLoop);

    animation.reset({ moving: true });
    assert.equal(animation.currentClip, 'WALK');
    assert.equal(animation.terminalState, null);
    assert.equal(action.isRunning(), false);
    close(animation.actions.get('WALK').time, 0);
    assert.ok(node(animation, 'Wavy_open_mouth').morphTargetInfluences.every(value => value === 0));
    assert.deepEqual(node(animation, 'Tear_Left').scale.toArray(), [0, 0, 0]);
    assert.equal(animation.playItemCollected(), true);
  }
});

test('pause freezes both fades and clip time, then continues without a jump', t => {
  const animation = loaded(t);
  animation.handleEvent(PUMPKIN_EVENT.CANDY_COLLECTED);
  advance(animation, .06);
  const time = animation.mixer.time;
  const pose = snapshot(animation.root);
  const weights = [...animation.actions].map(([name, action]) => [name, action.getEffectiveWeight()]);
  animation.setPaused(true);
  advance(animation, 5);
  close(animation.mixer.time, time);
  assert.deepEqual(snapshot(animation.root), pose);
  assert.deepEqual([...animation.actions].map(([name, action]) => [name, action.getEffectiveWeight()]), weights);
  animation.setPaused(false);
  animation.update(.025);
  close(animation.mixer.time, time + .025);
  assert.equal(animation.currentClip, 'CANDY_COLLECTED');
});

test('rapid blend reversals retain normalized weights and settle on the newest clip', t => {
  const animation = loaded(t);
  for (let i = 0; i < 15; i++) {
    animation.setMoving(i % 2 === 0);
    animation.update(.017);
    const active = [...animation.actions.values()].filter(action => action.isScheduled());
    close(active.reduce((sum, action) => sum + action.getEffectiveWeight(), 0), 1);
  }
  animation.playItemCollected();
  animation.update(.017);
  animation.handleEvent(PUMPKIN_EVENT.CANDY_COLLECTED);
  animation.update(.017);
  animation.handleEvent(PUMPKIN_EVENT.HIT);
  advance(animation, .3);
  const active = [...animation.actions].filter(([, action]) => action.isScheduled());
  assert.deepEqual(active.map(([name]) => name), ['HIT']);
  close(active[0][1].getEffectiveWeight(), 1);
});

test('each clone owns its face and motion while source geometry and materials stay untouched', t => {
  const beforeSource = snapshot(source.scene);
  const first = loaded(t), second = loaded(t);
  const beforeSecond = snapshot(second.root);
  const mouth = node(first, 'Wavy_open_mouth');
  const otherMouth = node(second, 'Wavy_open_mouth');
  const sourceMouth = source.scene.getObjectByName('Wavy_open_mouth');
  assert.notEqual(mouth.morphTargetInfluences, otherMouth.morphTargetInfluences);
  assert.notEqual(mouth.morphTargetInfluences, sourceMouth.morphTargetInfluences);
  assert.equal(mouth.geometry, sourceMouth.geometry);
  assert.equal(mouth.material, sourceMouth.material);
  first.handleEvent(PUMPKIN_EVENT.FAILED);
  advance(first, .6);
  assert.ok(mouth.morphTargetInfluences[3] > .1, 'SOB expression should animate');
  assert.ok(node(first, 'Tear_Left').scale.length() > 0, 'tears should animate');
  assert.deepEqual(snapshot(second.root), beforeSecond);
  assert.deepEqual(snapshot(source.scene), beforeSource);
});

test('rejects missing/duplicate/invalid clips and malformed inputs explicitly', t => {
  for (const invalid of [null, {}, { scene: source.scene }]) {
    assert.throws(() => new PumpkinAnimationController(invalid), TypeError);
  }
  for (const invalid of [-1, NaN, Infinity]) {
    assert.throws(() => new PumpkinAnimationController(source, { fadeSeconds: invalid }), RangeError);
  }
  assert.throws(() => new PumpkinAnimationController({ ...source, animations: source.animations.slice(1) }), /exactly one IDLE/);
  assert.throws(() => new PumpkinAnimationController({ ...source, animations: [...source.animations, source.animations[0]] }), /exactly one IDLE/);
  const invalidDuration = source.animations[0].clone();
  invalidDuration.duration = 0;
  assert.throws(() => new PumpkinAnimationController({ ...source, animations: [invalidDuration, ...source.animations.slice(1)] }), /positive, finite duration/);
  const animation = loaded(t);
  for (const invalid of [-1, 4, 1.5, '0', null, undefined, true, NaN]) assert.equal(animation.handleEvent(invalid), false);
  assert.equal(animation.currentClip, 'IDLE');
  for (const invalid of [-.1, NaN, Infinity, undefined]) assert.throws(() => animation.update(invalid), RangeError);
});

test('dispose releases mixer bindings and listener without disposing shared resources', t => {
  const first = loaded(t), second = loaded(t);
  const mouth = node(first, 'Wavy_open_mouth');
  let disposals = 0;
  const onDispose = () => disposals++;
  mouth.geometry.addEventListener('dispose', onDispose);
  mouth.material.addEventListener('dispose', onDispose);
  const action = first.actions.get('IDLE');
  first.dispose();
  first.dispose();
  assert.equal(action.isRunning(), false);
  assert.equal(first.mixer.stats.actions.inUse, 0);
  assert.equal(first.mixer.stats.bindings.inUse, 0);
  assert.equal(first.mixer.hasEventListener('finished', first._onFinished), false);
  assert.equal(disposals, 0);
  assert.throws(() => first.update(.1), /disposed/);
  assert.throws(() => first.handleEvent(PUMPKIN_EVENT.HIT), /disposed/);
  const before = second.mixer.time;
  second.update(.1);
  close(second.mixer.time, before + .1);
  mouth.geometry.removeEventListener('dispose', onDispose);
  mouth.material.removeEventListener('dispose', onDispose);
});

function loadedModel(t) {
  const model = createPumpkinModel();
  t.after(() => model.dispose());
  model.setAsset(source);
  return model;
}

test('model wrapper preserves neutral size, floor offset and world transform in all seven clips', t => {
  const model = loadedModel(t);
  const visual = model.group.getObjectByName('Pumpkin_witch_visual');
  close(visual.scale.x, .26 / .675682932138443);
  close(visual.position.y, .02);
  close(visual.rotation.y, Math.PI / 2);
  const visualScale = visual.scale.clone(), visualPosition = visual.position.clone();
  model.group.position.set(7, .2, -4);
  model.group.rotation.y = 1.7;
  model.group.visible = false;
  const position = model.group.position.clone(), rotation = model.group.quaternion.clone();
  const cases = [
    ['IDLE', { moving: false }, { s: 'run', round: 1 }],
    ['WALK', { moving: true }, { s: 'run', round: 1 }],
    ['ITEM_COLLECTED', { events: [{ id: 1, type: 'ITEM_COLLECTED' }] }, { s: 'run', round: 1 }],
    ['CANDY_COLLECTED', { events: [{ id: 2, type: 'CANDY_COLLECTED' }] }, { s: 'run', round: 1 }],
    ['HIT', { events: [{ id: 3, type: 'HIT' }] }, { s: 'run', round: 1 }],
    ['CLEARED', {}, { s: 'clear', round: 1 }],
    ['FAILED', {}, { s: 'over', round: 2 }],
  ];
  for (const [name, input, game] of cases) {
    model.setState(input, game, { now: 0 });
    for (let i = 0; i < 20; i++) model.update(.025, i * 25);
    assert.equal(model.animation.currentClip, name);
    assert.ok(visual.scale.equals(visualScale));
    assert.ok(visual.position.equals(visualPosition));
    assert.ok(model.group.position.equals(position));
    close(model.group.quaternion.angleTo(rotation), 0);
    assert.equal(model.group.visible, false);
  }
});

test('late model loading applies result or movement state without replaying old pickups', t => {
  for (const [game, moving, expected] of [
    [{ s: 'run', round: 1 }, true, 'WALK'],
    [{ s: 'clear', round: 1 }, false, 'CLEARED'],
    [{ s: 'over', round: 1 }, false, 'FAILED'],
  ]) {
    const model = createPumpkinModel();
    t.after(() => model.dispose());
    model.setState({ moving, events: [{ id: 1, type: 'CANDY_COLLECTED' }] }, game);
    model.setState({ moving, events: [{ id: 2, type: 'ITEM_COLLECTED' }] }, game);
    model.setAsset(source);
    assert.equal(model.animation.currentClip, expected);
    assert.equal(model.group.getObjectByName('Pumpkin_loading_fallback'), undefined);
  }
});

test('invalid model clips keep loading fallback and allow a later valid asset', t => {
  const model = createPumpkinModel();
  t.after(() => model.dispose());
  model.group.visible = false;
  assert.throws(() => model.setAsset({ ...source, animations: source.animations.filter(clip => clip.name !== 'HIT') }), /HIT/);
  assert.ok(model.group.getObjectByName('Pumpkin_loading_fallback'));
  assert.equal(model.group.getObjectByName('Pumpkin_witch_visual'), undefined);
  assert.equal(model.animation, null);
  assert.equal(model.group.visible, false);
  assert.equal(model.setAsset(source), true);
  assert.equal(model.group.visible, false);
});

test('cloak preserves animated morph faces, source emissive colors and instance isolation', t => {
  const model = loadedModel(t), other = loadedModel(t);
  const cloak = createPumpkinCloak(model.group);
  t.after(() => cloak.dispose());
  const mouth = model.group.getObjectByName('Wavy_open_mouth');
  const otherMouth = other.group.getObjectByName('Wavy_open_mouth');
  const original = source.scene.getObjectByName('Wavy_open_mouth').material;
  assert.notEqual(mouth.material, original);
  assert.equal(otherMouth.material, original);
  assert.equal(mouth.material.color.getHex(), original.color.getHex());
  assert.equal(mouth.material.emissive.getHex(), original.emissive.getHex());
  cloak.setActive(true, true);
  model.setState({}, { s: 'over', round: 1 });
  for (let i = 0; i < 24; i++) {
    model.update(.025);
    cloak.update(.025);
  }
  assert.ok(mouth.morphTargetInfluences[3] > .1);
  close(mouth.material.opacity, original.opacity * .35);
  assert.equal(mouth.material.emissive.getHex(), original.emissive.getHex());
  assert.ok(otherMouth.morphTargetInfluences.every(value => value === 0));
  assert.equal(otherMouth.material.opacity, original.opacity);
  cloak.setActive(false, true);
  close(mouth.material.opacity, original.opacity);
  close(mouth.material.emissiveIntensity, original.emissiveIntensity);
  cloak.dispose();
  assert.equal(mouth.material, original);
});

test('model disposal stops only its own mixer and future wrapper updates safely do nothing', t => {
  const model = loadedModel(t), other = loadedModel(t);
  const first = model.animation, second = other.animation;
  model.setState({ moving: true }, { s: 'run', round: 1 });
  model.update(.25);
  model.dispose();
  const stopped = first.mixer.time;
  assert.equal(first.mixer.stats.actions.inUse, 0);
  model.setState({}, { s: 'clear', round: 1 });
  model.update(1);
  close(first.mixer.time, stopped);
  assert.equal(model.setAsset(source), false);
  const before = second.mixer.time;
  other.update(.25);
  close(second.mixer.time, before + .25);
});
