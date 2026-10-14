// 부우 GLB 모델 로드와 크기·바닥 높이 맞춤.

import * as THREE from 'three';
import { clone } from 'three/addons/utils/SkeletonUtils.js';
import { createBooAnimation } from './booAnimation.js';
import { disposeScene } from './sceneResources.js';

export const BOO_URL = '/assets/models/boo_plush_ghost_animated_v3.glb';

// Appearance only: enlarge the previous torso uniformly by 1.5, keeping floor clearance.
// The supplied GLB faces +Z; the game's character heading is local +X.
const MODEL_SCALE = 1.5;
const BODY_WIDTH = 0.28 * MODEL_SCALE;
const FLOAT_HEIGHT = 0.05;

export function createBooModel() {
  const group = new THREE.Group();
  group.name = 'Boo';
  const fallback = new THREE.Mesh(new THREE.SphereGeometry(BODY_WIDTH / 2, 20, 16),
    new THREE.MeshStandardMaterial({ color: 0xf6f4ff, emissive: 0xdfe4ff, emissiveIntensity: 0.35 }));
  fallback.name = 'Boo_loading_fallback';
  fallback.scale.y = 1.25;
  fallback.position.y = FLOAT_HEIGHT + BODY_WIDTH / 2 * 1.25;
  fallback.castShadow = true;

  // These light settings are visual effects, never detection/capture conditions.
  const flash = new THREE.SpotLight(0xffd27a, 10, 6, THREE.MathUtils.degToRad(30), 0.45, 1.6);
  flash.name = 'Boo_flashlight';
  flash.position.set(0.21 * MODEL_SCALE, FLOAT_HEIGHT + 0.13 * MODEL_SCALE, 0.14 * MODEL_SCALE);
  flash.target.position.set(flash.position.x + 0.54, 0, flash.position.z);
  flash.castShadow = true;
  flash.shadow.mapSize.set(1024, 1024);
  flash.shadow.camera.near = 0.05;
  flash.shadow.camera.far = 6;
  flash.shadow.bias = -0.002;
  const glow = new THREE.PointLight(0xe8ecff, 0.6, 1, 2);
  glow.position.y = FLOAT_HEIGHT + 0.17 * MODEL_SCALE;
  group.add(fallback, flash, flash.target, glow);
  let animation = null, asset = null, lens = null, disposed = false, state = null;
  const lensCenter = new THREE.Vector3(), lightPosition = new THREE.Vector3();
  const lightDirection = new THREE.Vector3(), lensRotation = new THREE.Quaternion();
  const groupRotation = new THREE.Quaternion();

  function setAsset(gltf) {
    if (disposed) return false;
    if (asset) throw new Error('Boo model already has an asset');
    // All five scene roots are required: the skinned meshes are siblings of the
    // bones. Each instance gets independent bones/actions, borrowing mesh data.
    const instance = clone(gltf.scene);
    instance.updateMatrixWorld(true);
    const bounds = new THREE.Box3();
    instance.traverse((node) => {
      if (!node.isMesh) return;
      for (let parent = node; parent; parent = parent.parent) {
        if (parent.name === 'Boo_Status_Billboard') return;
      }
      bounds.union(new THREE.Box3().setFromObject(node));
    });
    // The old asset's Body_and_curled_tail lookup did not match any node, so
    // its full neutral mesh width determined size. Those meshes are unchanged
    // in v3. Exclude ONLY new icons and measure once, before starting the mixer.
    const width = bounds.getSize(new THREE.Vector3()).x;
    if (!Number.isFinite(width) || width <= 0) throw new Error('Boo model has invalid bounds');
    const player = createBooAnimation(instance, gltf.animations ?? []);
    const visual = new THREE.Group();
    visual.name = 'Boo_plush_visual';
    visual.add(instance);
    visual.rotation.y = Math.PI / 2;
    visual.scale.setScalar(BODY_WIDTH / width);
    visual.position.y = FLOAT_HEIGHT - bounds.min.y * visual.scale.y;
    visual.updateMatrixWorld(true);
    instance.traverse((node) => {
      if (node.isMesh) { node.castShadow = true; node.receiveShadow = true; }
    });

    asset = instance; animation = player;
    lens = asset.getObjectByName('Flashlight_Convex_warm_light_lens');
    if (lens?.geometry) {
      lens.geometry.computeBoundingBox();
      lens.geometry.boundingBox.getCenter(lensCenter);
    }
    group.remove(fallback);
    disposeScene(fallback);
    group.add(visual);
    animation.setState(state);
    update(0);
    return true;
  }

  function setState(value) {
    if (disposed) return;
    state = value;
    animation?.setState(value);
  }

  function reset(value) {
    if (disposed) return;
    state = value;
    animation?.reset(value);
  }

  function update(delta, camera) {
    if (disposed) return;
    animation?.update(delta, camera);
    if (!lens) return;
    // Follow the animated hand without touching any GLB transform. The source
    // lamp points +Z; retain the old downward aim and light range in group space.
    lens.updateWorldMatrix(true, false);
    lens.getWorldQuaternion(lensRotation);
    group.getWorldQuaternion(groupRotation);
    lightDirection.set(0, 0, 1).applyQuaternion(lensRotation).applyQuaternion(groupRotation.invert());
    lightPosition.copy(lensCenter); lens.localToWorld(lightPosition);
    group.worldToLocal(lightPosition);
    flash.position.copy(lightPosition).addScaledVector(lightDirection, 0.006);
    flash.target.position.copy(flash.position).addScaledVector(lightDirection, 0.54);
    flash.target.position.y -= lightPosition.y;
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    animation?.dispose();
    const skeletons = new Set();
    asset?.traverse(node => { if (node.isSkinnedMesh) skeletons.add(node.skeleton); });
    skeletons.forEach(skeleton => skeleton.dispose());
    // Geometry/material/texture belong to the GLTF owner, not this clone.
    // QuarterView owns its fresh load and releases it with disposeScene(scene).
    lens = null;
  }

  return { group, setAsset, setState, reset, update, dispose, get animation() { return animation; } };
}
