// 망토 페이드가 펌킨 모든 부위에 적용되고 공유 부우 재질은 건드리지 않는지 검사.

import assert from 'node:assert/strict';
import test from 'node:test';
import * as THREE from 'three';
import { createPumpkinCloak } from '../src/game/pumpkinCloak.js';

const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-8, `${a} != ${b}`);

test('cloak fades every Pumpkin part from original opacity, without touching shared Boo materials', () => {
  const root = new THREE.Group();
  const opaque = new THREE.MeshStandardMaterial({ opacity: 1, emissive: 0xff6600, emissiveIntensity: 2, alphaTest: .5 });
  const translucent = new THREE.MeshStandardMaterial({ opacity: .8, transparent: true, depthWrite: false });
  const boo = new THREE.Mesh(new THREE.BoxGeometry(), opaque);
  for (const name of ['body', 'face', 'eyes', 'cheeks', 'hat', 'arms', 'boots', 'lollipop']) {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(), name === 'face' ? [opaque, translucent] : opaque);
    mesh.name = name; mesh.castShadow = name !== 'eyes'; root.add(mesh);
  }
  const glow = new THREE.PointLight(0xff8800, .6); root.add(glow);
  const cloak = createPumpkinCloak(root);
  const owned = root.children.filter(n => n.isMesh).flatMap(n => [].concat(n.material));
  cloak.setActive(true); cloak.update(.1);
  close(root.children[0].material.opacity, .675);
  cloak.update(.1);
  for (const mesh of root.children.filter(n => n.isMesh)) {
    const materials = [].concat(mesh.material);
    for (const [index, material] of materials.entries()) {
      close(material.opacity, (index === 1 ? .8 : 1) * .35);
      assert.equal(material.transparent, true); assert.equal(material.depthWrite, false);
      assert.equal(material.depthTest, true); // Walls continue to occlude the character.
    }
    assert.equal(mesh.castShadow, false);
  }
  close(glow.intensity, .06); close(root.children[0].material.emissiveIntensity, .4);
  close(root.children[0].material.alphaTest, .175); // Alpha-masked parts cannot vanish entirely.
  root.position.set(3, 0, -4); root.rotation.y = 2;
  for (let n = 0; n < 200; n++) { cloak.setActive(true); cloak.update(.016); }
  close(root.children[0].material.opacity, .35);
  assert.deepEqual(root.children.filter(n => n.isMesh).flatMap(n => [].concat(n.material)), owned);
  assert.equal(root.visible, true); assert.equal(boo.material, opaque);
  assert.equal(opaque.opacity, 1); assert.equal(opaque.emissiveIntensity, 2);
  cloak.setActive(false); cloak.update(.2);
  assert.equal(root.children[0].material.opacity, 1);
  assert.equal(root.children[0].material.transparent, false);
  assert.equal(root.children[0].material.depthWrite, true);
  assert.equal(root.children[0].castShadow, true);
  assert.equal(root.getObjectByName('eyes').castShadow, false);
  assert.equal(root.getObjectByName('face').material[1].opacity, .8);
  assert.equal(root.getObjectByName('face').material[1].transparent, true);
  assert.equal(root.getObjectByName('face').material[1].depthWrite, false);
  close(glow.intensity, .6); cloak.dispose();
  assert.equal(root.children[0].material, opaque);
  assert.equal(boo.material.opacity, 1);
});

test('reconnect and late assets inherit cloak; invalid pose visibility is never overridden', () => {
  const root = new THREE.Group();
  const fallback = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial());
  root.add(fallback);
  const cloak = createPumpkinCloak(root);
  cloak.setActive(true, true);
  close(fallback.material.opacity, .35);
  cloak.release(); root.remove(fallback);
  const loaded = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ opacity: .9 }));
  root.add(loaded); cloak.refresh();
  close(loaded.material.opacity, .9 * .35);
  root.visible = false; cloak.update(.2); assert.equal(root.visible, false);
  cloak.setActive(false, true); close(loaded.material.opacity, .9);
  assert.equal(root.visible, false); cloak.dispose();
});
