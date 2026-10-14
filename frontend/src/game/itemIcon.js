// HUD 아이템 칸 아이콘. 맵 위의 3D 모래시계·망토 모델을 한 번 찍어 이미지로 만든다.

import * as THREE from 'three';
import { createCloakModel, createHourglassModel, disposeArtObject } from './interactionModels.js';

// HUD용 아이템 아이콘: 맵 위에 놓이는 3D 아이템(createHourglassModel / createCloakModel)을 그대로 한 번 그려 이미지로 만든다.
// 같은 모델이라 모양·색이 맵과 항상 같고, 한 번만 그린 뒤 WebGL을 바로 놓아 준다 (쿼터뷰와 컨텍스트를 다투지 않는다).
const WIDTH = 180, HEIGHT = 300;
// 모델마다 크기가 달라 카메라 구도가 다르다: 모래시계는 키가 크고 좁고, 망토는 아래가 넓다
const ICONS = {
  hourglass: { create: createHourglassModel, camera: [0, 1.25, 2.9], target: [0, 0.47, 0] },
  cloak: { create: createCloakModel, camera: [0, 1.1, 3.4], target: [0, 0.5, 0] },
};
const cached = {};

export function itemIconUrl(kind) {
  if (cached[kind] !== undefined) return cached[kind];
  cached[kind] = '';  // 그릴 수 없으면 빈 문자열: 화면은 글자 아이콘으로 대신한다
  const icon = ICONS[kind];
  if (!icon) return cached[kind];
  let renderer;
  try {
    const canvas = document.createElement('canvas');
    canvas.width = WIDTH; canvas.height = HEIGHT;
    renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, preserveDrawingBuffer: true });
    renderer.setClearColor(0x000000, 0);
    renderer.setSize(WIDTH, HEIGHT, false);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.25;
    const scene = new THREE.Scene();
    // 아트 미리보기(ArtPropPreview)의 아이템과 같은 조명
    scene.add(new THREE.HemisphereLight(0xe4dbff, 0x645251, 1.7));
    const light = new THREE.DirectionalLight(0xffdec0, 3.5); light.position.set(-3, 7, 4); scene.add(light);
    const rim = new THREE.DirectionalLight(0x8aafff, 1.5); rim.position.set(2, 4, -3); scene.add(rim);
    const model = icon.create();
    scene.add(model.group);
    const camera = new THREE.PerspectiveCamera(23, WIDTH / HEIGHT, 0.1, 20);
    camera.position.set(...icon.camera);
    camera.lookAt(...icon.target);
    renderer.render(scene, camera);
    cached[kind] = canvas.toDataURL('image/png');
    disposeArtObject(scene);
  } catch {
    cached[kind] = '';
  } finally {
    if (renderer) { renderer.dispose(); renderer.forceContextLoss(); }
  }
  return cached[kind];
}
