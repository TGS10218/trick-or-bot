// 맵 바깥 장식이 지도·플레이 영역·시야를 침범하지 않고 공유 인스턴스를 쓰는지 검사.

import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import * as THREE from 'three';
import { createExteriorEnvironment, cameraGroundBounds } from '../src/game/createExteriorEnvironment.js';
import { createExteriorModelKit } from '../src/game/exteriorModels.js';
import { createMapEnvironment } from '../src/game/createMapEnvironment.js';
import { getLevelTheme } from '../src/game/levelThemes.js';
import { disposeScene } from '../src/game/sceneResources.js';

const catalog = JSON.parse(readFileSync(new URL('../.art-preview/session.json', import.meta.url)));
const session = catalog.session;
const { map } = session;
const poses = [[-4.58, -1.74], [-3.59, 3.061], [-0.94, 2.911], [-1.04, -1.689], [-4.49, .661], [-2.54, -1.839]];
function followCamera(x, y, aspect) {
  const camera = new THREE.PerspectiveCamera(45, aspect, .05, 100);
  camera.position.set(x, 2.2, -y + 1.8);
  camera.lookAt(x, .15, -y); camera.updateMatrixWorld(true);
  return camera;
}

test('every exterior theme fits its declared complete footprint and contains no gameplay lights or markers', () => {
  for (let level = 1; level <= 5; level++) {
    const kit = createExteriorModelKit(getLevelTheme(level));
    const all = new THREE.Group();
    for (const [kind, footprint] of Object.entries(kit.footprints)) for (const far of [false, true]) for (let variant = 0; variant < 12; variant++) {
      const model = kit.create(kind, { variant, far }); all.add(model);
      const bounds = new THREE.Box3().setFromObject(model);
      assert.ok(bounds.min.y >= -1e-6);
      assert.ok(bounds.max.y <= footprint.height + 1e-6, `${level}/${kind} height`);
      model.traverse(node => {
        assert.ok(!node.isLight && !node.castShadow);
        if (node.geometry) {
          const position = node.geometry.attributes.position, point = new THREE.Vector3();
          for (let i = 0; i < position.count; i++) {
            point.fromBufferAttribute(position, i).applyMatrix4(node.matrixWorld);
            assert.ok(Math.hypot(point.x, point.z) <= footprint.radius + 1e-6, `${level}/${kind} swept radius`);
          }
        }
        assert.ok(!/pad-center|visual-fan|treat-house|roof-lamp/.test(node.name));
      });
    }
    kit.disposeUnused(); disposeScene(all);
  }
});

test('all transformed scenery stays outside the map, uses shared instances and respects reserved art space', () => {
  const original = JSON.stringify(map);
  for (let level = 1; level <= 5; level++) {
    const theme = getLevelTheme(level);
    const exclusion = { minX: map.ox - 2.5, maxX: map.ox - 1, minZ: -.8, maxZ: .8 };
    const exterior = createExteriorEnvironment(map, theme, { exclusions: [exclusion] });
    const bounds = exterior.group.userData.plan.bounds;
    assert.ok(exterior.group.userData.drawBatches <= 45);
    assert.ok(exterior.group.userData.instanceCount > 500);
    for (const mesh of exterior.group.children.filter(node => node.isInstancedMesh)) {
      assert.equal(mesh.castShadow, false);
      mesh.geometry.computeBoundingBox();
      for (let i = 0; i < mesh.count; i++) {
        const matrix = new THREE.Matrix4(); mesh.getMatrixAt(i, matrix);
        const box = mesh.geometry.boundingBox.clone().applyMatrix4(matrix);
        for (const area of [bounds, exclusion]) assert.ok(box.max.x < area.minX || box.min.x > area.maxX || box.max.z < area.minZ || box.min.z > area.maxZ, `${level}: ${mesh.name} overlaps protected space`);
      }
    }
    assert.equal(JSON.stringify(map), original);
    disposeScene(exterior.group);
  }
});

test('continuous floor covers edge and overview cameras through ultrawide aspect without changing the play floor', () => {
  const theme = getLevelTheme(3), environment = createMapEnvironment(map, theme);
  const floor = environment.getObjectByName('map-floor');
  const originalRepeat = floor.material.map.repeat.clone();
  const exterior = createExteriorEnvironment(map, theme, { floor });
  const ground = exterior.group.getObjectByName('exterior-continuous-ground');
  for (const aspect of [.5, 1838 / 934, 32 / 9]) {
    const cameras = poses.map(([x, y]) => followCamera(x, y, aspect));
    const center = new THREE.Vector3(map.ox + map.w * map.res / 2, 0, -(map.oy + map.h * map.res / 2));
    const overview = new THREE.PerspectiveCamera(45, aspect, .05, 100);
    const span = Math.max(map.h * map.res, map.w * map.res / aspect);
    const distance = span / (2 * Math.tan(THREE.MathUtils.degToRad(22.5))) * 1.22;
    overview.position.copy(center).add(new THREE.Vector3(0, distance * .86, distance * .52)); overview.lookAt(center);
    cameras.push(overview);
    for (const camera of cameras) {
      exterior.update(camera);
      const seen = cameraGroundBounds(camera, ground.position.y);
      const plane = new THREE.Box3().setFromObject(ground);
      assert.ok(plane.min.x < seen.min.x && plane.max.x > seen.max.x && plane.min.z < seen.min.z && plane.max.z > seen.max.z);
    }
  }
  assert.deepEqual(floor.material.map.repeat, originalRepeat);
  const scene = new THREE.Group(); scene.add(environment, exterior.group); disposeScene(scene);
});

test('exterior cannot block rays to the player, EXIT, candies or Boo from tested edge cameras', () => {
  const exterior = createExteriorEnvironment(map, getLevelTheme(3));
  exterior.group.updateMatrixWorld(true);
  const meshes = exterior.group.children.filter(node => node.isInstancedMesh);
  const targets = [[session.gate.x, session.gate.y, .15], ...session.candies.map(c => [c.x, c.y, .12]), [-3.11, 1.93, .2]];
  for (const [x, y] of poses) {
    const camera = followCamera(x, y, 1838 / 934);
    for (const [tx, ty, height] of [[x, y, .18], ...targets]) {
      const point = new THREE.Vector3(tx, height, -ty);
      const ray = new THREE.Raycaster(camera.position, point.clone().sub(camera.position).normalize(), 0, point.distanceTo(camera.position) - .01);
      assert.equal(ray.intersectObjects(meshes, false).length, 0, `exterior blocks ${tx},${ty} from ${x},${y}`);
    }
  }
  disposeScene(exterior.group);
});

test('scene disposal releases shared exterior geometry, material and textures exactly once', () => {
  const theme = getLevelTheme(3), environment = createMapEnvironment(map, theme);
  const exterior = createExteriorEnvironment(map, theme, { floor: environment.getObjectByName('map-floor') });
  const scene = new THREE.Group(); scene.add(environment, exterior.group);
  const resources = new Set();
  scene.traverse(node => {
    if (node.geometry) resources.add(node.geometry);
    for (const material of [].concat(node.material ?? [])) {
      resources.add(material);
      for (const value of Object.values(material)) if (value?.isTexture) resources.add(value);
    }
  });
  const counts = new Map();
  for (const resource of resources) resource.addEventListener('dispose', () => counts.set(resource, (counts.get(resource) ?? 0) + 1));
  disposeScene(scene);
  for (const resource of resources) assert.equal(counts.get(resource), 1);
});
