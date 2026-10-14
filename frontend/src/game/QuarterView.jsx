// 3D 쿼터뷰(Three.js) 렌더러. 지도·사탕·탈출문·펌킨·부우·트릿 집·아이템을 그리고 서버 상태를 반영한다.

import React, { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { toWorld, yawToRotY, mapBounds } from './quarterProjection.js';
import { getLevelTheme } from './levelThemes.js';
import { createMapEnvironment } from './createMapEnvironment.js';
import { createExteriorEnvironment } from './createExteriorEnvironment.js';
import { createInteractionEnvironment } from './createInteractionEnvironment.js';
import { createCharacterModels } from './characterModels.js';
import { createPumpkinCloak } from './pumpkinCloak.js';
import { BOO_URL } from './booModel.js';
import { PUMPKIN_URL } from './pumpkinModel.js';
import { createExitModel } from './exitModel.js';
import { createCandyEffectsFactory } from './candyEffects.js';
import { disposeScene } from './sceneResources.js';
import { createPoseInterpolator } from './poseInterpolation.js';
import './game.css';

const CAM_OFFSET = new THREE.Vector3(0, 2.2, 1.8);
const LOOK_OFFSET = new THREE.Vector3(0, 0.15, 0);
const CANDY_URL = '/assets/models/plush_candy.glb';

// themeLevel/cameraMode only override visuals in the isolated art preview.
// Live positions, collection and exit readiness come from the existing engine.
export default function QuarterView({ session, pose, boo, booState = null, booRound, pumpkinAnimation: pumpkinInput, pumpkinGame, exitClear, collected, gate, artZonePreview, debugZones = false, cameraFocus, themeLevel, cameraMode = 'follow', frozen = false, interpolateMotion = true, onPumpkinClip, onExitClearComplete }) {
  const canvasRef = useRef(null);
  const modelsRef = useRef(null);
  const frozenRef = useRef(frozen);
  const dirtyRef = useRef(true);
  const wasFrozenRef = useRef(frozen);
  const cameraFocusRef = useRef(cameraFocus);
  cameraFocusRef.current = cameraFocus;
  // 펌킨 애니메이션 이름이 바뀌면 알린다 (HUD 초상이 같은 표정을 보여 준다)
  const onPumpkinClipRef = useRef(onPumpkinClip);
  onPumpkinClipRef.current = onPumpkinClip;
  const onExitClearCompleteRef = useRef(onExitClearComplete);
  onExitClearCompleteRef.current = onExitClearComplete;
  if (wasFrozenRef.current !== frozen) { dirtyRef.current = true; wasFrozenRef.current = frozen; }
  frozenRef.current = frozen;

  useEffect(() => {
    if (!session) return;
    const canvas = canvasRef.current;
    canvas.dataset.candyAsset = 'loading';
    canvas.dataset.booAsset = 'loading';
    canvas.dataset.pumpkinAsset = 'loading';
    const theme = getLevelTheme(themeLevel ?? session.lv);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(theme.background);
    const camera = new THREE.PerspectiveCamera(45, 1, 0.05, 100);
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;
    scene.add(new THREE.AmbientLight(0xffffff, theme.light.ambient));
    scene.add(new THREE.HemisphereLight(theme.light.color, theme.light.ground, 0.35));
    const moon = new THREE.DirectionalLight(theme.light.color, theme.light.moon);
    moon.position.set(3, 8, 4); scene.add(moon);

    // One warm stage light belongs to the scene, outside Pumpkin's cloak materials.
    const clearSpotlight = new THREE.Group();
    clearSpotlight.name = 'clear-spotlight';
    clearSpotlight.visible = false;
    const clearLight = new THREE.SpotLight(0xfff1d0, 9, 4, .22, .85, 1.5);
    clearLight.position.set(0, 2.4, 0);
    const clearBeam = new THREE.Mesh(new THREE.ConeGeometry(.53, 2.4, 48, 1, true),
      new THREE.ShaderMaterial({
        transparent: true, depthWrite: false, side: THREE.DoubleSide,
        vertexShader: `varying vec3 beamNormal; varying vec3 beamView; varying float beamHeight;
          void main() {
            vec4 viewPosition = modelViewMatrix * vec4(position, 1.0);
            beamNormal = normalMatrix * normal; beamView = -viewPosition.xyz; beamHeight = uv.y;
            gl_Position = projectionMatrix * viewPosition;
          }`,
        fragmentShader: `varying vec3 beamNormal; varying vec3 beamView; varying float beamHeight;
          void main() {
            float edge = pow(abs(dot(normalize(beamNormal), normalize(beamView))), 0.8);
            float floorFade = smoothstep(0.0, 0.32, beamHeight);
            gl_FragColor = vec4(1.0, 0.92, 0.79, 0.18 * edge * floorFade);
          }`,
      }));
    clearBeam.position.y = 1.2;
    clearSpotlight.add(clearLight, clearLight.target, clearBeam);
    scene.add(clearSpotlight);

    const interactions = createInteractionEnvironment(session, theme);
    const environment = createMapEnvironment(session.map, theme, { wallReplacements: interactions.wallReplacements });
    scene.add(environment, interactions.group);
    const exterior = createExteriorEnvironment(session.map, theme, {
      floor: environment.getObjectByName('map-floor'),
      exclusions: [...interactions.exclusions,
        { x: session.gate.x, z: -session.gate.y, radius: Math.max(session.gate.zoneR, 0.35) }],
    });
    scene.add(exterior.group);
    canvas.dataset.exteriorTheme = theme.slug;
    canvas.dataset.exteriorObjects = String(exterior.group.userData.plan.placements.length);
    canvas.dataset.exteriorBatches = String(exterior.group.userData.drawBatches);
    const candies = new Map();
    const createCandyEffects = session.candies.length ? createCandyEffectsFactory() : null;
    for (const cd of session.candies) {
      const holder = new THREE.Group();
      holder.position.copy(toWorld(cd.x, cd.y));
      holder.userData.float = [];
      // Visible while the real GLB loads, or if the asset request fails.
      const fallback = new THREE.Mesh(new THREE.SphereGeometry(0.065, 16, 12),
        new THREE.MeshStandardMaterial({ color: 0xffbc55, emissive: 0xffa536, emissiveIntensity: 1 }));
      fallback.position.y = 0.1; holder.add(fallback); holder.userData.fallback = fallback;
      holder.add(createCandyEffects());
      scene.add(holder); candies.set(cd.id, holder);
    }
    let disposed = false;
    new GLTFLoader().load(CANDY_URL, (gltf) => {
      if (disposed || !candies.size) { disposeScene(gltf.scene); return; }
      for (const holder of candies.values()) {
        holder.remove(holder.userData.fallback); disposeScene(holder.userData.fallback);
        const model = gltf.scene.clone(true); model.scale.setScalar(0.05);
        holder.userData.float = ['Candy', 'Magic_accents_optional']
          .map((name) => model.getObjectByName(name)).filter(Boolean)
          .map((node) => ({ node, baseY: node.position.y }));
        holder.add(model);
      }
      canvas.dataset.candyAsset = 'loaded';
      dirtyRef.current = true;
    }, undefined, () => { if (!disposed) canvas.dataset.candyAsset = 'fallback'; });

    const exit = createExitModel(session.gate, theme); scene.add(exit.group);
    const { pumpkin, boo: booModel, replacePumpkinAsset, replaceBooAsset, booAnimation, pumpkinAnimation } = createCharacterModels();
    const pumpkinMotion = createPoseInterpolator();
    const booMotion = createPoseInterpolator();
    const cloak = createPumpkinCloak(pumpkin, theme.characterEffects?.cloak);
    pumpkin.visible = booModel.visible = false; scene.add(pumpkin, booModel);
    new GLTFLoader().load(PUMPKIN_URL, (gltf) => {
      if (disposed) { disposeScene(gltf.scene); return; }
      try {
        cloak.release();
        replacePumpkinAsset(gltf);
        cloak.refresh();
        canvas.dataset.pumpkinAsset = 'loaded';
      } catch (error) {
        disposeScene(gltf.scene);
        cloak.refresh();
        canvas.dataset.pumpkinAsset = 'fallback';
        console.warn('Pumpkin model could not be prepared:', error);
      }
      dirtyRef.current = true;
    }, undefined, () => {
      if (!disposed) { canvas.dataset.pumpkinAsset = 'fallback'; dirtyRef.current = true; }
    });
    const ice = new THREE.Mesh(new THREE.IcosahedronGeometry(.34, 1), new THREE.MeshPhysicalMaterial({
      color: 0x9ae5ff, transparent: true, opacity: .24, roughness: .18, metalness: .12, depthWrite: false }));
    ice.name = 'boo-freeze-shell'; ice.position.y = .28; ice.scale.set(1, 1.18, 1);
    ice.visible = false; booModel.add(ice);
    new GLTFLoader().load(BOO_URL, (gltf) => {
      if (disposed) { disposeScene(gltf.scene); return; }
      try {
        replaceBooAsset(gltf);
        canvas.dataset.booAsset = booAnimation.animation.iconsComplete ? 'loaded' : 'degraded';
      } catch (error) {
        disposeScene(gltf.scene);
        canvas.dataset.booAsset = 'fallback';
        console.warn('Boo model could not be prepared:', error);
      }
      dirtyRef.current = true;
    }, undefined, (error) => {
      if (!disposed) {
        canvas.dataset.booAsset = 'fallback'; dirtyRef.current = true;
        console.warn(`Boo animation asset failed to load: ${BOO_URL}`, error);
      }
    });
    modelsRef.current = {
      pumpkin, boo: booModel, booAnimation, booRound, pumpkinAnimation, candies, exit, interactions, ice, cloak, clearSpotlight,
      pumpkinMotion, booMotion, motionRound: pumpkinGame?.round, motionGeneration: pumpkinInput?.generation,
      lastPumpkinPose: undefined, lastBooPose: undefined, motionFrozen: frozen, interpolateMotion,
      exitClear: undefined, visualUpdatedAt: performance.now(),
    };
    canvas.dataset.treatCount = String(interactions.treats.size);
    canvas.dataset.webcamCount = String(interactions.webcams.size);
    canvas.dataset.hourglassCount = String([...interactions.items.values()].filter(item => item.group.userData.itemKind === 'hourglass').length);
    canvas.dataset.cloakCount = String([...interactions.items.values()].filter(item => item.group.userData.itemKind === 'cloak').length);
    canvas.dataset.cameraMode = cameraMode;
    const bounds = mapBounds(session.map);
    const center = toWorld(bounds.cx, bounds.cy);
    const setOverview = () => {
      const span = Math.max(bounds.height, bounds.width / camera.aspect);
      const distance = span / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))) * 1.22;
      if (cameraMode === 'topdown') {
        camera.up.set(0, 0, -1); camera.position.copy(center).add(new THREE.Vector3(0, distance, 0));
      } else camera.position.copy(center).add(new THREE.Vector3(0, distance * 0.86, distance * 0.52));
      camera.lookAt(center);
    };
    let camFollowing = false, cameraPoseRevision = pumpkinMotion.revision;
    const resize = () => {
      const width = Math.max(1, canvas.clientWidth), height = Math.max(1, canvas.clientHeight);
      renderer.setSize(width, height, false); camera.aspect = width / height; camera.updateProjectionMatrix();
      if (cameraMode !== 'follow' || !camFollowing) setOverview();
      dirtyRef.current = true;
    };
    const observer = new ResizeObserver(resize); observer.observe(canvas); resize();
    const want = new THREE.Vector3(), look = new THREE.Vector3(), camLook = new THREE.Vector3();
    let frame, last = performance.now(), animationTime = 0, frameCount = 0, reportedClear = null;
    const loop = (now) => {
      const models = modelsRef.current;
      const visualDt = Math.max(0, (now - models.visualUpdatedAt) / 1000);
      models.visualUpdatedAt = now;
      const dt = Math.min(0.1, Math.max(0, (now - last) / 1000)); last = now;
      if (frozenRef.current && !dirtyRef.current && !cloak.transitioning && !exit.visuallyActive) { frame = requestAnimationFrame(loop); return; }
      dirtyRef.current = false;
      if (!frozenRef.current) {
        animationTime += dt;
        // Animate the display transform between received poses. Authoritative
        // engine coordinates remain untouched for all gameplay/HUD decisions.
        place(pumpkin, pumpkinMotion.sample(now));
        place(booModel, booMotion.sample(now));
      }
      if (cameraPoseRevision !== pumpkinMotion.revision) {
        cameraPoseRevision = pumpkinMotion.revision;
        camFollowing = false; // Reset/teleport/resume must not sweep across the map.
      }
      canvas.dataset.pumpkinDisplayPose = JSON.stringify(pumpkin.visible
        ? [pumpkin.position.x, -pumpkin.position.z, pumpkin.rotation.y] : null);
      if (cameraMode === 'follow' && pumpkin.visible) {
        const focus = cameraFocusRef.current ? toWorld(...cameraFocusRef.current) : pumpkin.position;
        want.copy(focus).add(CAM_OFFSET); look.copy(focus).add(LOOK_OFFSET);
        if (!camFollowing || frozenRef.current) { camera.position.copy(want); camLook.copy(look); camFollowing = true; }
        else { const a = 1 - Math.exp(-dt / 0.25); camera.position.lerp(want, a); camLook.lerp(look, a); }
        camera.lookAt(camLook);
      }
      exit.update(frozenRef.current ? 0 : dt);
      // Clear presentation keeps its own real-time clock, even when gameplay
      // or the hidden-camera view freezes the ordinary scene animations.
      exit.updateVisuals(visualDt);
      canvas.dataset.exitClearPhase = exit.group.userData.clearPhase;
      canvas.dataset.exitClearOpacity = JSON.stringify(exit.fadeMaterials.map(value => Number(value.opacity.toFixed(3))));
      canvas.dataset.exitCelebrationActive = String(exit.celebration.active);
      canvas.dataset.exitCelebrationPlayCount = String(exit.celebration.group.userData.playCount);
      canvas.dataset.exitVisibleParticles = String(exit.celebration.group.userData.visibleParticleCount);
      canvas.dataset.exitVisibleConfetti = String(exit.celebration.group.userData.visibleConfettiCount);
      if (!exit.clearComplete) reportedClear = null;
      interactions.update(frozenRef.current ? 0 : dt);
      cloak.update(dt);
      canvas.dataset.pumpkinOpacityMultiplier = pumpkin.userData.cloakOpacityMultiplier.toFixed(3);
      let index = 0;
      for (const holder of candies.values()) {
        const bob = 0.25 * Math.sin(animationTime * 2.5 + index++ * 2);
        for (const { node, baseY } of holder.userData.float) node.position.y = baseY + bob;
      }
      if (clearSpotlight.visible) clearSpotlight.position.copy(pumpkin.position);
      exterior.update(camera);
      pumpkinAnimation.update(frozenRef.current ? 0 : dt, now);
      const pumpkinClip = pumpkinAnimation.animation?.currentClip ?? 'loading';
      if (canvas.dataset.pumpkinClip !== pumpkinClip) onPumpkinClipRef.current?.(pumpkinClip);
      canvas.dataset.pumpkinClip = pumpkinClip;
      booAnimation.update(frozenRef.current || ice.visible ? 0 : dt, camera);
      canvas.dataset.booClip = booAnimation.animation?.clipName ?? 'loading';
      renderer.render(scene, camera);
      if (exit.clearComplete && (!reportedClear || reportedClear.round !== exit.clearRound)) {
        reportedClear = { round: exit.clearRound };
        onExitClearCompleteRef.current?.(exit.clearRound);
      }
      if (++frameCount === 1 || frameCount % 30 === 0) {
        canvas.dataset.drawCalls = String(renderer.info.render.calls);
        canvas.dataset.triangles = String(renderer.info.render.triangles);
      }
      frame = requestAnimationFrame(loop);
    };
    frame = requestAnimationFrame(loop);
    return () => {
      disposed = true; modelsRef.current = null; cancelAnimationFrame(frame); observer.disconnect();
      exit.dispose(); cloak.dispose(); pumpkinAnimation.dispose(); booAnimation.dispose(); disposeScene(scene); renderer.dispose();
    };
  }, [session, themeLevel, cameraMode]);

  useEffect(() => {
    const models = modelsRef.current; if (!models) return;
    dirtyRef.current = true;
    models.clearSpotlight.visible = pumpkinGame?.s === 'clear' && !!pose;
    canvasRef.current.dataset.clearSpotlight = String(models.clearSpotlight.visible);
    const resetMotion = models.motionRound !== pumpkinGame?.round
      || models.motionGeneration !== pumpkinInput?.generation
      || models.booRound !== booRound || models.interpolateMotion !== interpolateMotion;
    const resumeMotion = models.motionFrozen && !frozen;
    const now = performance.now();
    const receivePose = (model, motion, next, previous) => {
      // Unrelated HUD/timer renders must not timestamp the same packet again.
      if (next === previous && !resetMotion && !resumeMotion) return;
      if (interpolateMotion && frozen && model.visible && next && !resetMotion) return;
      const revision = motion.revision;
      motion.push(next, now, { snap: resetMotion || resumeMotion || !interpolateMotion });
      if (revision !== motion.revision) place(model, motion.sample(now));
    };
    receivePose(models.pumpkin, models.pumpkinMotion, pose, models.lastPumpkinPose);
    receivePose(models.boo, models.booMotion, boo, models.lastBooPose);
    models.lastPumpkinPose = pose; models.lastBooPose = boo;
    models.motionRound = pumpkinGame?.round; models.motionGeneration = pumpkinInput?.generation;
    models.motionFrozen = frozen; models.interpolateMotion = interpolateMotion;
    canvasRef.current.dataset.pumpkinPoseTarget = JSON.stringify(pose ?? null);
    models.pumpkinAnimation.setState(pumpkinInput, pumpkinGame, { frozen, visible: !!pose });
    if (models.booRound !== booRound) {
      models.booRound = booRound;
      models.booAnimation.reset(booState);
    } else models.booAnimation.setState(booState);
    const got = new Set(collected ?? []);
    for (const [id, holder] of models.candies) holder.visible = !got.has(id);
    // gt.op is the server exit_enabled signal. Never derive success from candy count.
    const enabled = gate?.op != null;
    models.exit.setEnabled(enabled);
    if (models.exitClear !== exitClear) {
      // The first effect frame must exclude time before the server confirmed
      // clear (for example a long asset-loading frame). syncClear seeks any
      // already elapsed live time, and subsequent frames advance from here.
      const now = performance.now();
      models.exit.syncClear(exitClear, now);
      models.exitClear = exitClear; models.visualUpdatedAt = now;
    }
    models.interactions.setPreviewState(artZonePreview, debugZones, pose);
    models.ice.visible = artZonePreview?.effects?.boo_frozen === true;
    models.cloak.setActive(artZonePreview?.effects?.pumpkin_cloaked === true, artZonePreview?.initial === true);
    canvasRef.current.dataset.pumpkinCloaked = String(artZonePreview?.effects?.pumpkin_cloaked === true);
    canvasRef.current.dataset.booFrozen = String(models.ice.visible);
    canvasRef.current.dataset.visibleHourglasses = String([...models.interactions.items.values()].filter(item => item.group.visible && item.group.userData.itemKind === 'hourglass').length);
    canvasRef.current.dataset.visibleCloaks = String([...models.interactions.items.values()].filter(item => item.group.visible && item.group.userData.itemKind === 'cloak').length);
    canvasRef.current.dataset.webcamStates = JSON.stringify([...models.interactions.webcams].map(([id, model]) => [id, model.group.userData.detected === true]));
    canvasRef.current.dataset.treatStages = JSON.stringify([...models.interactions.treats].map(([id, model]) => [id, model.group.userData.visualStage]));
    canvasRef.current.dataset.treatPadStates = JSON.stringify([...models.interactions.treats].map(([id, model]) => [id, model.group.userData.padState]));
    canvasRef.current.dataset.webcamDetected = String((artZonePreview?.webcams ?? artZonePreview?.webcam)?.some(item => item.detected === true) ?? false);
    canvasRef.current.dataset.exitEnabled = String(enabled);
    canvasRef.current.dataset.visibleCandies = String([...models.candies.values()].filter((c) => c.visible).length);
  }, [session, pose, boo, booState, booRound, pumpkinInput, pumpkinGame, exitClear, frozen, collected, gate, artZonePreview, debugZones, cameraFocus, themeLevel, cameraMode, interpolateMotion]);

  return <canvas ref={canvasRef} className="pr-quarter" aria-label="할로윈 3D 맵" />;
}

function place(model, pose) {
  model.visible = !!pose;
  if (!pose) return;
  model.position.copy(toWorld(pose[0], pose[1]));
  model.rotation.y = yawToRotY(pose[2]);
}
