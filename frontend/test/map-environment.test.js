// 다섯 테마가 실제 지도의 벽과 빈 통로를 그대로 보존하는지 검사.

import assert from 'node:assert/strict';
import test from 'node:test';
import { existsSync, readFileSync } from 'node:fs';
import * as THREE from 'three';
import { extractMapLayout, createMapEnvironment } from '../src/game/createMapEnvironment.js';
import { createInteractionEnvironment } from '../src/game/createInteractionEnvironment.js';
import { LEVEL_THEMES } from '../src/game/levelThemes.js';
import { disposeScene } from '../src/game/sceneResources.js';

function fixture() {
  const rows = [
    '111111111111111',
    '100000000000001',
    '100011100000001',
    '100010100000001',
    '100011100000001',
    '100000000000001',
    '100000001110001',
    '100000001010001',
    '100000001110001',
    '111111111111111',
  ];
  const values = rows.join('').split('').map(Number);
  const bits = Buffer.alloc(Math.ceil(values.length / 8));
  values.forEach((value, index) => { if (value) bits[index >> 3] |= 1 << (index & 7); });
  return { w: rows[0].length, h: rows.length, res: 0.05, ox: -3.21, oy: 1.27, occ: bits.toString('base64') };
}

function dispose(group) {
  const geometries = new Set(), materials = new Set(), textures = new Set();
  group.traverse(node => {
    if (node.geometry) geometries.add(node.geometry);
    if (node.material) materials.add(node.material);
  });
  for (const material of materials) {
    for (const value of Object.values(material)) if (value?.isTexture) textures.add(value);
    material.dispose();
  }
  for (const geometry of geometries) geometry.dispose();
  for (const texture of textures) texture.dispose();
}

function verifyMap(map) {
  const { occupied, rectangles } = extractMapLayout(map);
  const represented = new Uint8Array(map.w * map.h);
  for (const rect of rectangles) {
    for (let row = rect.row; row < rect.row + rect.rows; row++) {
      for (let col = rect.col; col < rect.col + rect.cols; col++) represented[row * map.w + col]++;
    }
  }
  assert.deepEqual(represented, occupied, 'merged wall foundation must represent every wall cell exactly once');
  let referenceAnchors;
  for (const theme of Object.values(LEVEL_THEMES)) {
    const environment = createMapEnvironment(map, theme);
    assert.deepEqual(environment.userData.wallRectangles, rectangles);
    referenceAnchors ??= environment.userData.decorationAnchors;
    assert.deepEqual(environment.userData.decorationAnchors, referenceAnchors, 'theme changes must not move display anchors');
    assert.ok(environment.userData.drawBatches < 40, 'repeated wall/art parts must remain instanced');
    environment.traverse(node => {
      if (!node.isInstancedMesh) return;
      node.geometry.computeBoundingBox();
      for (let index = 0; index < node.count; index++) {
        const matrix = new THREE.Matrix4();
        node.getMatrixAt(index, matrix);
        const box = node.geometry.boundingBox.clone().applyMatrix4(matrix);
        // Test conservative full model-part bounds, not just anchor centers.
        // Float32 instance matrices require epsilon at exact cell boundaries.
        const epsilon = 1e-6;
        const col0 = Math.floor((box.min.x - map.ox + epsilon) / map.res);
        const col1 = Math.floor((box.max.x - map.ox - epsilon) / map.res);
        const row0 = map.h - 1 - Math.floor((-box.min.z - map.oy - epsilon) / map.res);
        const row1 = map.h - 1 - Math.floor((-box.max.z - map.oy + epsilon) / map.res);
        for (let row = row0; row <= row1; row++) for (let col = col0; col <= col1; col++) {
          assert.ok(row >= 0 && row < map.h && col >= 0 && col < map.w && occupied[row * map.w + col],
            `${theme.slug}: ${node.name}[${index}] protrudes into nonoccupied cell (${row}, ${col})`);
        }
      }
    });
    dispose(environment);
  }
}

test('all five themes preserve hollow obstacles and free paths including full ornament bounds', () => verifyMap(fixture()));

const previewPath = new URL('../.art-preview/session.json', import.meta.url);
test('all five themes preserve the exported real map at the session API boundary', {
  skip: !existsSync(previewPath) && 'Generate the offline preview session first.',
}, () => {
  const payload = JSON.parse(readFileSync(previewPath, 'utf8'));
  for (const level of payload.levels ?? []) {
    assert.deepEqual(level.session.map, payload.session.map, 'actual level configs must share the common PGM');
  }
  verifyMap((payload.session ?? payload).map);
});

const overlaps = (a, b, epsilon = 1e-6) => a.minX < b.maxX - epsilon && a.maxX > b.minX + epsilon &&
  a.minZ < b.maxZ - epsilon && a.maxZ > b.minZ + epsilon;
const area = rect => (rect.maxX - rect.minX) * (rect.maxZ - rect.minZ);
const totalArea = rectangles => rectangles.reduce((sum, rectangle) => sum + area(rectangle), 0);
const close = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-6, `${actual} != ${expected}`);
function instanceFootprints(group, name) {
  const result = [], matrix = new THREE.Matrix4();
  group.traverse(node => {
    if (!node.isInstancedMesh || (name && node.name !== name)) return;
    node.geometry.computeBoundingBox();
    for (let i = 0; i < node.count; i++) {
      node.getMatrixAt(i, matrix);
      const box = node.geometry.boundingBox.clone().applyMatrix4(matrix);
      result.push({ minX: box.min.x, maxX: box.max.x, minZ: box.min.z, maxZ: box.max.z });
    }
  });
  return result;
}

function verifyOpening(map, replacements, theme = LEVEL_THEMES[4]) {
  const before = JSON.stringify(map), occupied = extractMapLayout(map).occupied;
  const original = createMapEnvironment(map, theme);
  const opened = createMapEnvironment(map, theme, { wallReplacements: replacements });
  try {
    const { wallRenderFootprints: kept, wallRemovedFootprints: removed } = opened.userData;
    assert.ok(removed.length > 0, 'opening removes actual occupied wall geometry');
    assert.deepEqual(opened.userData.wallRectangles, original.userData.wallRectangles);
    assert.equal(opened.userData.occupiedCellCount, original.userData.occupiedCellCount);
    close(totalArea(kept) + totalArea(removed), totalArea(original.userData.wallRenderFootprints));
    close(totalArea(kept) + totalArea(removed), occupied.reduce((sum, value) => sum + value, 0) * map.res ** 2);
    for (const footprint of kept) for (const cut of replacements) assert.ok(!overlaps(footprint, cut));
    for (const cut of removed) assert.ok(replacements.some(replacement =>
      replacement.minX <= cut.minX && replacement.maxX >= cut.maxX &&
      replacement.minZ <= cut.minZ && replacement.maxZ >= cut.maxZ));

    // Inspect the rendered mesh instances as well as metadata: no foundation,
    // soft wall course or ornament may remain in the declared opening.
    for (const footprint of instanceFootprints(opened)) for (const cut of replacements) {
      assert.ok(!overlaps(footprint, cut), 'actual wall/ornament instance still fills the opening');
    }
    const foundation = instanceFootprints(opened, 'box-wall');
    assert.equal(foundation.length, kept.length);
    close(totalArea(foundation), totalArea(kept));
    for (const untouched of original.userData.wallRenderFootprints.filter(footprint =>
      replacements.every(replacement => !overlaps(footprint, replacement)))) {
      assert.ok(kept.some(footprint => ['minX', 'maxX', 'minZ', 'maxZ', 'rectangleIndex']
        .every(key => footprint[key] === untouched[key])), 'an unrelated wall section changed');
    }
    assert.deepEqual(extractMapLayout(map).occupied, occupied);
    assert.equal(JSON.stringify(map), before, 'visual opening must not mutate map/robot occupancy');
    return removed;
  } finally { dispose(original); dispose(opened); }
}

test('visual wall replacement cuts real geometry while retaining exact occupied-map area', () => {
  const map = fixture();
  verifyOpening(map, [{ id: 'cottage', minX: map.ox + .285, maxX: map.ox + .455,
    minZ: -map.oy - .5, maxZ: -map.oy - .45 }]);
});

for (const levelNumber of [4, 5]) test(`level ${levelNumber} keeps the original fence opening and pad independent of the house visual offset`, {
  skip: !existsSync(previewPath) && 'Generate the offline preview session first.',
}, () => {
  const payload = JSON.parse(readFileSync(previewPath, 'utf8'));
  const session = payload.levels.find(level => level.session.lv === levelNumber).session;
  const before = JSON.stringify(session);
  const theme = LEVEL_THEMES[levelNumber];
  const art = createInteractionEnvironment(session, theme, { labels: false });
  const mountTheme = structuredClone(theme);
  delete mountTheme.interactions.treatById['treat-4-2'].houseVisualOffset;
  const mountedArt = createInteractionEnvironment(session, mountTheme, { labels: false });
  try {
    assert.equal(art.wallReplacements.length, 1);
    assert.deepEqual(art.wallReplacements, mountedArt.wallReplacements,
      'moving the displayed house must not move, widen or close the existing fence cut');
    const removed = verifyOpening(session.map, art.wallReplacements, LEVEL_THEMES[levelNumber]);
    art.group.updateMatrixWorld(true);
    mountedArt.group.updateMatrixWorld(true);
    const house = art.treats.get('treat-4-2');
    const core = mountedArt.treats.get('treat-4-2').house.getObjectByName(levelNumber === 4
      ? 'reference-cottage-broad-cream-stem' : 'reference-fortress-solid-quilt-core');
    assert.ok(core, 'the original wall mount must have a solid house body');
    const raycaster = new THREE.Raycaster();
    // The original mount fills the cut. The subsequent user-directed visual
    // translation intentionally keeps the cut/occupancy fixed and may expose it;
    // do not silently recut walls or rotate/resize the house to hide that gap.
    for (const cut of removed) for (const fx of [.05, .25, .5, .75, .95]) for (const fz of [.05, .5, .95]) {
      const x = cut.minX + (cut.maxX - cut.minX) * fx, z = cut.minZ + (cut.maxZ - cut.minZ) * fz;
      raycaster.set(new THREE.Vector3(x, .60, z), new THREE.Vector3(0, -1, 0));
      assert.ok(raycaster.intersectObject(core, false).length > 0, `house body leaves a gap at ${x}, ${z}`);
    }
    const pad = house.pad.getWorldPosition(new THREE.Vector3());
    const rule = session.treatZones.find(zone => zone.id === 't2');
    assert.deepEqual(pad.toArray(), [rule.x, 0, -rule.y]);
    // Lower structural meshes may not intrude into the fixed pad disc.
    house.house.traverse(node => {
      if (!node.isMesh || node.material.transparent || node.material.depthWrite === false) return;
      const box = new THREE.Box3().setFromObject(node);
      if (box.min.y > .35) return;
      const dx = Math.max(box.min.x - pad.x, 0, pad.x - box.max.x);
      const dz = Math.max(box.min.z - pad.z, 0, pad.z - box.max.z);
      assert.ok(Math.hypot(dx, dz) > rule.r, `${node.name} covers the fixed pad`);
    });
    assert.equal(JSON.stringify(session), before);
  } finally { disposeScene(art.group); disposeScene(mountedArt.group); }
  for (const level of payload.levels.filter(level => ![4, 5].includes(level.session.lv))) {
    const other = createInteractionEnvironment(level.session, LEVEL_THEMES[level.session.lv], { labels: false });
    assert.deepEqual(other.wallReplacements, [], `level ${level.session.lv} must keep its fences`);
    disposeScene(other.group);
  }
});
