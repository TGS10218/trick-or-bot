// 다섯 테마가 실제 지도의 벽과 빈 통로를 그대로 보존하는지 검사.

import assert from 'node:assert/strict';
import test from 'node:test';
import { existsSync, readFileSync } from 'node:fs';
import * as THREE from 'three';
import { extractMapLayout, createMapEnvironment } from '../src/game/createMapEnvironment.js';
import { LEVEL_THEMES } from '../src/game/levelThemes.js';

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
