// 부우 GLB 클립(IDLE·PATROL·SUSPECT·CHASE·SEARCH)을 HUD 상태 문자열에 맞춰 재생한다.

import * as THREE from 'three';

export const BOO_CLIP_BY_STATE = Object.freeze({
  0: 'IDLE', 1: 'PATROL', 2: 'SUSPECT', 3: 'CHASE', 4: 'SEARCH',
});

// Existing /ws/game HUD contract is a lowercase string, not the ROS enum.
// The server merges IDLE, PATROL and stale ROS input into "patrol". That lost
// distinction cannot be recovered here; never infer it from motion or time.
const HUD_STATE = Object.freeze({ patrol: 1, suspect: 2, chase: 3, search: 4 });
export function booStateFromHud(value) {
  return typeof value === 'string' && Object.hasOwn(HUD_STATE, value) ? HUD_STATE[value] : null;
}

function clipForState(value) {
  return typeof value === 'number' && Object.hasOwn(BOO_CLIP_BY_STATE, value)
    ? BOO_CLIP_BY_STATE[value] : 'IDLE';
}

const CROSSFADE_SECONDS = 0.2;

export function createBooAnimation(root, clips) {
  const names = Object.values(BOO_CLIP_BY_STATE);
  const byName = new Map();
  for (const name of names) {
    const matches = clips.filter(clip => clip.name === name);
    if (matches.length !== 1 || !Number.isFinite(matches[0].duration) || matches[0].duration <= 0) {
      throw new Error(`Boo animation: required clip ${name} is missing, duplicated or invalid`);
    }
    byName.set(name, matches[0]);
  }
  const billboard = root.getObjectByName('Boo_Status_Billboard');
  const question = root.getObjectByName('Boo_Question_Icon');
  const exclamation = root.getObjectByName('Boo_Exclamation_Icon');
  const iconsComplete = !!(billboard && question && exclamation);
  if (!iconsComplete) console.warn('Boo animation: v3 status icon nodes are missing; character playback remains available');
  const missingIcons = [!question && 'Boo_Question_Icon', !exclamation && 'Boo_Exclamation_Icon'].filter(Boolean);
  if (missingIcons.length) {
    for (const [name, clip] of byName) {
      // Avoid one native binding warning per absent track, without modifying
      // the source clips another complete instance may still be using.
      const usable = clip.tracks.filter(track => !missingIcons.some(icon => track.name.startsWith(`${icon}.`)));
      byName.set(name, new THREE.AnimationClip(name, clip.duration, usable, clip.blendMode));
    }
  }
  const mixer = new THREE.AnimationMixer(root);
  const actions = new Map(names.map(name => [name, mixer.clipAction(byName.get(name)).setLoop(THREE.LoopRepeat, Infinity)]));
  const weights = new Map(names.map(name => [name, 0]));
  const fromWeights = new Map(weights);
  const parentRotation = new THREE.Quaternion(), cameraRotation = new THREE.Quaternion();
  let current = null, fadeTime = CROSSFADE_SECONDS, disposed = false;

  function showIcons() {
    if (question) question.visible = current === 'SEARCH';
    if (exclamation) exclamation.visible = current === 'SUSPECT';
  }

  function setState(value) {
    if (disposed) return;
    const name = clipForState(value);
    if (name === current) { showIcons(); return; }
    const first = current === null;
    current = name;
    showIcons(); // Gate immediately, including while the two scale tracks blend.
    for (const key of names) fromWeights.set(key, weights.get(key));
    const next = actions.get(name);
    if (!next.isRunning()) next.reset();
    next.stopFading().stopWarping();
    next.enabled = true; next.paused = false;
    next.setEffectiveTimeScale(1).setEffectiveWeight(first ? 1 : weights.get(name)).play();
    if (first) { weights.set(name, 1); fromWeights.set(name, 1); }
    fadeTime = first ? CROSSFADE_SECONDS : 0;
    mixer.update(0);
  }

  function update(delta, camera) {
    if (disposed) return;
    const dt = Number.isFinite(delta) && delta > 0 ? delta : 0;
    if (fadeTime < CROSSFADE_SECONDS) {
      fadeTime = Math.min(CROSSFADE_SECONDS, fadeTime + dt);
      const fraction = fadeTime / CROSSFADE_SECONDS;
      // Blend from the current weights on every new target. No timers or old
      // native fades can disable a reused action after a rapid state reversal.
      for (const [name, action] of actions) {
        const weight = THREE.MathUtils.lerp(fromWeights.get(name), name === current ? 1 : 0, fraction);
        weights.set(name, weight);
        action.setEffectiveWeight(weight);
        if (fraction === 1 && name !== current) action.stop();
      }
    }
    mixer.update(dt);
    if (billboard?.parent && camera) {
      billboard.parent.updateWorldMatrix(true, false);
      camera.updateWorldMatrix(true, false);
      billboard.parent.getWorldQuaternion(parentRotation);
      camera.getWorldQuaternion(cameraRotation);
      billboard.quaternion.copy(parentRotation).invert().multiply(cameraRotation);
      billboard.updateWorldMatrix(false, true);
    }
  }

  function reset(value) {
    if (disposed) return;
    mixer.stopAllAction();
    for (const name of names) weights.set(name, 0);
    current = null;
    setState(value);
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    mixer.stopAllAction(); mixer.uncacheRoot(root);
  }

  return { mixer, actions, iconsComplete, setState, update, reset, dispose, get clipName() { return current; } };
}
