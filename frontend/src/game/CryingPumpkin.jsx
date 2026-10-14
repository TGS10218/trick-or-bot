import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { PumpkinAnimationController, PUMPKIN_EVENT } from './PumpkinAnimationController.js';
import { PUMPKIN_URL } from './pumpkinModel.js';
import { createPumpkinCry } from './pumpkinCry.js';
import { disposeScene } from './sceneResources.js';

export default function CryingPumpkin() {
  const canvasRef = useRef(null);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    const canvas = canvasRef.current;
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
    } catch { return undefined; } // The existing failed portrait remains visible.
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.1;
    const scene = new THREE.Scene();
    const camera = new THREE.OrthographicCamera(-2.15 * 920 / 660, 2.15 * 920 / 660, 2.15, -2.15, .1, 30);
    camera.position.set(0, 2.3, 9); camera.lookAt(0, 2.05, 0);
    scene.add(new THREE.AmbientLight(0xffffff, 1.5));
    const key = new THREE.DirectionalLight(0xffe5c6, 2.1);
    key.position.set(-3, 6, 5); scene.add(key);
    const fill = new THREE.DirectionalLight(0xd8cdf6, .8);
    fill.position.set(3, 4, 3); scene.add(fill);
    let disposed = false, frame, controller;
    const observer = new ResizeObserver(() => {
      renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
      renderer.render(scene, camera);
    });
    observer.observe(canvas);
    new GLTFLoader().load(PUMPKIN_URL, (gltf) => {
      if (disposed) { disposeScene(gltf.scene); return; }
      scene.add(gltf.scene);
      try {
        controller = new PumpkinAnimationController(gltf, { fadeSeconds: 0 });
        controller.handleEvent(PUMPKIN_EVENT.FAILED);
        controller.update(0);
        gltf.scene.getObjectByName('Pumpkin_Witch').scale.setScalar(1);
        for (const name of ['Tear_Left', 'Tear_Right']) {
          gltf.scene.getObjectByName(name).traverse((node) => {
            if (!node.isMesh) return;
            if (/highlight|glint/i.test(node.name)) { node.visible = false; return; }
            // This GLTF load belongs only to this overlay, so materials are local.
            node.material.roughness = .92;
            node.material.metalness = 0;
            node.material.color.set('#afd7e0');
            node.material.emissive.set('#193b47');
            node.material.emissiveIntensity = .2;
          });
        }
        const sample = createPumpkinCry(gltf, controller);
        const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
        const start = performance.now();
        const draw = (now) => {
          if (disposed) return;
          sample(reducedMotion ? 3.2 : (now - start) / 1000);
          renderer.render(scene, camera);
          if (!reducedMotion) frame = requestAnimationFrame(draw);
        };
        draw(start);
        canvas.dataset.ready = 'true';
        setLoaded(true);
      } catch (error) {
        console.warn('Result Pumpkin could not be prepared:', error);
      }
    }, undefined, () => { if (!disposed) canvas.dataset.ready = 'fallback'; });
    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      observer.disconnect();
      controller?.dispose();
      disposeScene(scene);
      renderer.dispose();
    };
  }, []);

  return <div className="pr-crying-pumpkin" aria-hidden="true">
    {!loaded && <img src="/assets/ui/pumpkin_face_failed.webp" alt="" />}
    <canvas ref={canvasRef} style={{ opacity: loaded ? 1 : 0 }} />
  </div>;
}
