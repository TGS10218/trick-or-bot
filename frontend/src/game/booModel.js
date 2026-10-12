import * as THREE from 'three';
import { disposeScene } from './sceneResources.js';

export const BOO_URL = '/assets/models/boo_plush.glb';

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

  function setAsset(asset) {
    // Measure the torso, not the curled tail or extended flashlight. Keep the
    // asset's horizontal origin so the tail cannot shift the robot's visual pivot.
    asset.updateMatrixWorld(true);
    const body = asset.getObjectByName('Body_and_curled_tail');
    const width = new THREE.Box3().setFromObject(body ?? asset).getSize(new THREE.Vector3()).x;
    if (!Number.isFinite(width) || width <= 0) throw new Error('Boo model has invalid bounds');
    const visual = new THREE.Group();
    visual.name = 'Boo_plush_visual';
    visual.add(asset);
    visual.rotation.y = Math.PI / 2;
    visual.scale.setScalar(BODY_WIDTH / width);
    visual.position.y = FLOAT_HEIGHT - new THREE.Box3().setFromObject(visual).min.y;
    visual.updateMatrixWorld(true);
    asset.traverse((node) => {
      if (node.isMesh) { node.castShadow = true; node.receiveShadow = true; }
    });

    const lens = asset.getObjectByName('Flashlight_Convex_warm_light_lens');
    if (lens) {
      new THREE.Box3().setFromObject(lens).getCenter(flash.position);
      flash.position.x += 0.006; // Place the light just beyond the supplied lens.
      flash.target.position.set(flash.position.x + 0.54, 0, flash.position.z);
    }
    if (body) new THREE.Box3().setFromObject(body).getCenter(glow.position);
    group.remove(fallback);
    disposeScene(fallback);
    group.add(visual);
  }

  return { group, setAsset };
}
