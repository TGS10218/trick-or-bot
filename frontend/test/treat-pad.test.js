import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createTreatHouseModel } from '../src/game/interactionModels.js';
import { createInteractionEnvironment } from '../src/game/createInteractionEnvironment.js';
import { getLevelTheme } from '../src/game/levelThemes.js';
import { disposeScene } from '../src/game/sceneResources.js';

const catalog = JSON.parse(readFileSync(new URL('../.art-preview/session.json', import.meta.url)));
const sessionFor = level => structuredClone(catalog.levels.find(item => item.session.lv === level).session);
const materials = model => [model.padFill.material, model.padRim.material, model.padInnerRim.material];
const colors = model => materials(model).map(m => [m.color.getHex(), m.opacity, m.transparent]);
const lightFrame = model => model.risingLight.children.map(mesh => [mesh.position.toArray(), mesh.material.opacity]);

test('all theme pads restore idle art on exit and completed pads override green occupancy', () => {
  for (let themeLevel = 1; themeLevel <= 5; themeLevel++) {
    const model = createTreatHouseModel({ themeLevel, padRadius: .3 });
    try {
      const original = colors(model), padMatrix = model.pad.matrix.toArray();
      assert.equal(model.group.userData.padState, 'idle');
      assert.equal(model.risingLight.visible, false);
      model.setVisualState({ stage: 2, occupied: true });
      assert.equal(model.group.userData.padState, 'occupied');
      assert.equal(model.padFill.material.color.getHex(), 0x35ff79);
      assert.ok(model.padFill.material.opacity > original[0][1]);
      assert.equal(model.risingLight.visible, true);
      model.update(.4);
      model.setVisualState({ stage: 2, occupied: false });
      assert.deepEqual(colors(model), original);
      assert.equal(model.risingLight.visible, false);
      assert.deepEqual(model.lamps.map(lamp => lamp.material.emissiveIntensity > 0), [true, true, false]);
      model.setVisualState({ stage: 2, occupied: true });
      assert.equal(model.risingLight.visible, true);
      model.setVisualState({ stage: 3, completed: true, occupied: true });
      const grey = colors(model);
      assert.equal(model.group.userData.padState, 'completed');
      assert.equal(model.padFill.material.color.getHex(), 0x737c85);
      assert.equal(model.risingLight.visible, false);
      assert.ok(model.lamps.every(lamp => lamp.material.emissiveIntensity > 0));
      assert.ok(model.window.material.emissiveIntensity > 0);
      for (const occupied of [false, true]) {
        model.setVisualState({ stage: 3, completed: true, occupied });
        model.update(.4);
        assert.deepEqual(colors(model), grey);
        assert.equal(model.risingLight.visible, false);
      }
      assert.equal(model.padFill.geometry.parameters.radius, .3);
      assert.deepEqual(model.pad.matrix.toArray(), padMatrix);
    } finally { disposeScene(model.group); }
  }
});

test('pad light rises using elapsed time, pauses at dt zero, reuses and disposes resources', () => {
  const model = createTreatHouseModel({ themeLevel: 3, padRadius: .3 });
  const geometries = new Set(), materialSet = new Set();
  model.group.traverse(node => {
    if (node.geometry) geometries.add(node.geometry);
    if (node.material) materialSet.add(node.material);
  });
  const resources = [...geometries, ...materialSet];
  const disposed = new Map(resources.map(resource => [resource, 0]));
  for (const resource of resources) resource.addEventListener('dispose', () => disposed.set(resource, disposed.get(resource) + 1));
  model.setVisualState({ occupied: true });
  const before = lightFrame(model);
  model.update(.3);
  const running = lightFrame(model);
  assert.notDeepEqual(running, before);
  assert.ok(model.risingLight.children[1].position.y > before[1][0][1]);
  model.update(0);
  assert.deepEqual(lightFrame(model), running);
  model.update(NaN); model.update(-1);
  assert.deepEqual(lightFrame(model), running);
  for (let i = 0; i < 100; i++) model.update(.016);
  model.group.traverse(node => {
    if (node.geometry) assert.ok(geometries.has(node.geometry));
    if (node.material) assert.ok(materialSet.has(node.material));
  });
  model.setVisualState({ occupied: false });
  model.setVisualState({ occupied: true });
  assert.deepEqual(lightFrame(model), before);
  disposeScene(model.group);
  assert.ok([...disposed.values()].every(count => count === 1));
});

test('rule_id and actual map rule radius drive independent pad entry without changing progress', () => {
  const session = sessionFor(4), original = JSON.stringify(session);
  const art = createInteractionEnvironment(session, getLevelTheme(4), { labels: false });
  const left = art.treats.get('treat-4-2'), right = art.treats.get('treat-2-1');
  const leftRule = session.treatZones.find(zone => zone.id === 't2');
  const rightRule = session.treatZones.find(zone => zone.id === 't1');
  const state = { round: 'r1', status: 'authoritative', treat: [
    { id: 't1', stage: 1, elapsed_ms: 1333, completed: false },
    { id: 't2', stage: 2, elapsed_ms: 2666, completed: false },
  ] };
  const originalState = JSON.stringify(state);
  try {
    art.setPreviewState(state, false, [leftRule.x, leftRule.y, 0]);
    assert.equal(left.group.userData.padState, 'occupied');
    assert.equal(right.group.userData.padState, 'idle');
    assert.notEqual(left.padFill.material, right.padFill.material);
    assert.equal(left.group.userData.visualStage, 2);
    art.setPreviewState(state, false, [leftRule.x + leftRule.r, leftRule.y, 0]);
    assert.equal(left.group.userData.padState, 'occupied', 'radius boundary is included');
    art.setPreviewState(state, false, [leftRule.x + leftRule.r + .00001, leftRule.y, 0]);
    assert.equal(left.group.userData.padState, 'idle');
    assert.deepEqual(left.lamps.map(lamp => lamp.material.emissiveIntensity > 0), [true, true, false]);
    art.setPreviewState(state, false, [rightRule.x, rightRule.y, 0]);
    assert.equal(right.group.userData.padState, 'occupied');
    assert.equal(left.group.userData.padState, 'idle');
    for (const pose of [null, [], [NaN, leftRule.y], [leftRule.x, Infinity], ['-3.64', leftRule.y]]) {
      art.setPreviewState(state, false, pose);
      assert.equal(left.group.userData.padState, 'idle');
      assert.equal(right.group.userData.padState, 'idle');
    }
    assert.equal(JSON.stringify(state), originalState);
    assert.equal(JSON.stringify(session), original);
  } finally { disposeScene(art.group); }
});

test('server completion stays grey through reentry/missing pose and resets only on a new round', () => {
  const session = sessionFor(3), art = createInteractionEnvironment(session, getLevelTheme(3), { labels: false });
  const model = art.treats.get('treat-2-1'), zone = session.treatZones[0], pose = [zone.x, zone.y, 0];
  const message = (stage, completed) => ({ round: 'r1', status: 'authoritative', treat: [{ id: zone.id, stage, completed }] });
  try {
    art.setPreviewState(message(2, false), false, pose);
    assert.equal(model.group.userData.padState, 'occupied');
    art.setPreviewState(message(3, true), false, pose);
    assert.equal(model.group.userData.padState, 'completed');
    assert.equal(model.celebration.visible, true);
    art.update(2);
    assert.equal(model.celebration.visible, false);
    for (const position of [null, [zone.x + 1, zone.y, 0], pose]) {
      art.setPreviewState(message(3, true), false, position);
      assert.equal(model.group.userData.padState, 'completed');
      assert.equal(model.risingLight.visible, false);
      assert.equal(model.celebration.visible, false, 'completion celebration is not repeated');
    }
    art.setPreviewState({ round: 'r1', status: 'authoritative', treat: [] }, false, pose);
    assert.equal(model.group.userData.padState, 'completed');
    art.setPreviewState(message(0, false), false, pose);
    assert.equal(model.group.userData.padState, 'completed', 'same-round completion cannot regress');
    art.setPreviewState(null, false, null);
    assert.equal(model.group.userData.padState, 'completed');
    art.setPreviewState({ round: 'r2', status: 'authoritative', treat: [{ id: zone.id, stage: 0, completed: false }] });
    assert.equal(model.group.userData.padState, 'idle');
    assert.ok(model.lamps.every(lamp => lamp.material.emissiveIntensity === 0));
    assert.equal(model.celebration.visible, false);
    art.setPreviewState({ round: 'r2', status: 'authoritative', treat: [{ id: zone.id, stage: 0 }] }, false, pose);
    assert.equal(model.group.userData.padState, 'occupied');
  } finally { disposeScene(art.group); }
});

test('visual occupancy uses the rule radius, not art dimensions or an offset house', () => {
  const session = sessionFor(3), zone = session.treatZones[0];
  session.artZones.treat[0].radius_m = zone.r * 2; // Deliberately different art for this fixture only.
  const art = createInteractionEnvironment(session, getLevelTheme(3), { labels: false });
  try {
    const model = art.treats.get('treat-2-1'), state = { round: 'r', treat: [{ id: zone.id, stage: 1 }] };
    art.setPreviewState(state, false, [zone.x + zone.r * 1.5, zone.y]);
    assert.equal(model.group.userData.padState, 'idle');
    art.setPreviewState(state, false, [zone.x, zone.y]);
    assert.equal(model.group.userData.padState, 'occupied');
    model.house.position.set(20, 0, 20);
    art.setPreviewState(state, false, [zone.x, zone.y]);
    assert.equal(model.group.userData.padState, 'occupied');
  } finally { disposeScene(art.group); }
});
