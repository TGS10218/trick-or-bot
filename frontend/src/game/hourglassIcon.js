import * as THREE from 'three';
import { createHourglassModel, disposeArtObject } from './interactionModels.js';

// HUD용 모래시계 아이콘: 맵 위에 놓이는 3D 모래시계(createHourglassModel)를 그대로 한 번 그려 이미지로 만든다.
// 같은 모델이라 모양·색이 맵과 항상 같고, 한 번만 그린 뒤 WebGL을 바로 놓아 준다 (쿼터뷰와 컨텍스트를 다투지 않는다).
const WIDTH = 180, HEIGHT = 300;
let cached = null;

export function hourglassIconUrl() {
  if (cached !== null) return cached;
  cached = '';  // 그릴 수 없으면 빈 문자열: 화면은 글자 아이콘으로 대신한다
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
    // 아트 미리보기(ArtPropPreview)의 모래시계와 같은 조명
    scene.add(new THREE.HemisphereLight(0xe4dbff, 0x645251, 1.7));
    const light = new THREE.DirectionalLight(0xffdec0, 3.5); light.position.set(-3, 7, 4); scene.add(light);
    const rim = new THREE.DirectionalLight(0x8aafff, 1.5); rim.position.set(2, 4, -3); scene.add(rim);
    const model = createHourglassModel();
    scene.add(model.group);
    const camera = new THREE.PerspectiveCamera(23, WIDTH / HEIGHT, 0.1, 20);
    camera.position.set(0, 1.25, 2.9);
    camera.lookAt(0, 0.47, 0);
    renderer.render(scene, camera);
    cached = canvas.toDataURL('image/png');
    disposeArtObject(scene);
  } catch {
    cached = '';
  } finally {
    if (renderer) { renderer.dispose(); renderer.forceContextLoss(); }
  }
  return cached;
}
