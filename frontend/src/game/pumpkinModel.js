// 펌킨 GLB 모델 로드와 크기·바닥 높이 맞춤.

import * as THREE from 'three';
import { disposeScene } from './sceneResources.js';
import { PumpkinAnimationController } from './PumpkinAnimationController.js';
import { createPumpkinPlayback } from './pumpkinPlayback.js';

export const PUMPKIN_URL = '/assets/models/pumpkin_witch.glb';

// Match the previous body's diameter and boot clearance. The supplied model
// faces +Z; character headings in the game use local +X.
const BODY_WIDTH = 0.26;
const FLOOR_CLEARANCE = 0.02;

export function createPumpkinModel() {
  const group = new THREE.Group();
  group.name = 'Pumpkin';
  const fallback = new THREE.Mesh(new THREE.SphereGeometry(BODY_WIDTH / 2, 20, 16),
    new THREE.MeshStandardMaterial({ color: 0xf0821e, emissive: 0xff6a10, emissiveIntensity: 0.35 }));
  fallback.name = 'Pumpkin_loading_fallback';
  fallback.scale.y = 0.85;
  fallback.position.y = 0.17;
  fallback.castShadow = true;

  const glow = new THREE.PointLight(0xff8a20, 0.6, 1, 2);
  glow.position.y = 0.17;
  group.add(fallback, glow);
  const playback = createPumpkinPlayback();
  let animation = null, disposed = false;

  function setAsset(gltf) {
    if (disposed) return false;
    if (animation) throw new Error('Pumpkin model already has an asset');
    // The full hierarchy contains node tracks, morph faces, tears and stars.
    // This GLB has no skinning; clone(true) gives independent morph weights.
    const asset = gltf.scene.clone(true);
    // Size by the torso so the hat and lollipop cannot shrink the character.
    // Preserve the source's horizontal origin as the movement/rotation pivot.
    asset.updateMatrixWorld(true);
    const body = asset.getObjectByName('Pumpkin_body');
    const width = new THREE.Box3().setFromObject(body ?? asset).getSize(new THREE.Vector3()).x;
    if (!Number.isFinite(width) || width <= 0) throw new Error('Pumpkin model has invalid bounds');
    const visual = new THREE.Group();
    visual.name = 'Pumpkin_witch_visual';
    visual.add(asset);
    visual.rotation.y = Math.PI / 2;
    visual.scale.setScalar(BODY_WIDTH / width);
    visual.position.y = FLOOR_CLEARANCE - new THREE.Box3().setFromObject(visual).min.y;
    visual.updateMatrixWorld(true);
    asset.traverse((node) => {
      if (node.isMesh) { node.castShadow = true; node.receiveShadow = true; }
    });
    if (body) new THREE.Box3().setFromObject(body).getCenter(glow.position);
    const player = new PumpkinAnimationController({ scene: asset, animations: gltf.animations });
    animation = player;
    playback.attach(player);
    group.remove(fallback);
    disposeScene(fallback);
    group.add(visual);
    return true;
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    animation?.dispose();
    // Mesh data is borrowed from this scene's GLTF load; disposeScene owns it.
  }

  return {
    group, setAsset, dispose,
    setState: (input, game, options) => { if (!disposed) playback.setState(input, game, options); },
    update: (delta, now) => { if (!disposed) playback.update(delta, now); },
    get animation() { return animation; },
  };
}
