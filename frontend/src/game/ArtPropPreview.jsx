// 아트 미리보기의 개체 샘플. 트릿 집·파수꾼·모래시계·망토 모델을 게임과 분리해 전시한다.

import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { createTreatHouseModel, createWatcherModel, createHourglassModel, createCloakModel, disposeArtObject } from './interactionModels.js';
import './artPropPreview.css';

// Intentionally isolated from QuarterView, session data, sockets, and controls.
// Display positions and fan dimensions below are local specimen units, NOT map
// coordinates, zone configuration, item placement, or surveillance parameters.
export default function ArtPropPreview({ themeLevel = 1 }) {
  const canvasRef = useRef(null), modelsRef = useRef(null), soundRef = useRef(null);
  const [stage, setStage] = useState(0), [enabled, setEnabled] = useState(true);
  const [detected, setDetected] = useState(false), [itemsVisible, setItemsVisible] = useState(true);
  const [renderError, setRenderError] = useState('');
  const stateRef = useRef({ stage, enabled, detected, itemsVisible });
  stateRef.current = { stage, enabled, detected, itemsVisible };

  useEffect(() => {
    const canvas = canvasRef.current;
    let renderer;
    try { renderer = new THREE.WebGLRenderer({ canvas, antialias: true }); }
    catch { setRenderError('WebGL을 시작하지 못했습니다. 브라우저의 하드웨어 가속을 확인해 주세요.'); return undefined; }
    setRenderError('');
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.25;
    const scene = new THREE.Scene(); scene.background = new THREE.Color(0x151826);
    scene.add(new THREE.HemisphereLight(0xe4dbff, 0x645251, 1.7));
    const light = new THREE.DirectionalLight(0xffdec0, 3.5);
    light.position.set(-3, 7, 4); light.castShadow = true;
    light.shadow.mapSize.set(1024, 1024);
    light.shadow.camera.left = -5; light.shadow.camera.right = 5;
    light.shadow.camera.top = 4; light.shadow.camera.bottom = -4;
    light.shadow.normalBias = 0.025;
    scene.add(light);
    const rim = new THREE.DirectionalLight(0x8aafff, 1.5); rim.position.set(2, 4, -3); scene.add(rim);
    const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 50);
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(30, 20), new THREE.MeshStandardMaterial({ color: 0x232839, roughness: 1 }));
    floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true; scene.add(floor);
    const treat = createTreatHouseModel({ themeLevel });
    const watcher = createWatcherModel({ themeLevel, fanRadius: 1.25, fanAngleRad: Math.PI / 2 });
    const hourglass = createHourglassModel(), cloak = createCloakModel();
    // Gallery shelves, never interpreted as ROS map positions.
    treat.group.position.set(-2.05, 0, 0.30);
    watcher.group.position.set(-0.25, 0, -0.70);
    hourglass.group.position.set(1.25, 0, -0.25);
    cloak.group.position.set(2.40, 0, -0.25);
    scene.add(treat.group, watcher.group, hourglass.group, cloak.group);
    modelsRef.current = { treat, watcher, hourglass, cloak };
    const apply = () => {
      const s = stateRef.current;
      treat.setVisualState({ stage: s.stage, enabled: s.enabled });
      watcher.setVisualState({ detected: s.detected });
      hourglass.setVisualState({ visible: s.itemsVisible });
      cloak.setVisualState({ visible: s.itemsVisible });
    };
    apply();
    const resize = () => {
      const w = Math.max(1, canvas.clientWidth), h = Math.max(1, canvas.clientHeight);
      renderer.setSize(w, h, false); camera.aspect = w / h;
      // Fit all specimens on narrow screens without cropping the edges.
      const distance = Math.max(7, 5.3 / camera.aspect);
      camera.position.set(0.45, distance * 0.69, distance * 0.78);
      camera.lookAt(0, 0.4, -0.25); camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize); observer.observe(canvas); resize();
    let frame;
    const render = () => { frame = requestAnimationFrame(render); renderer.render(scene, camera); };
    render();
    return () => {
      cancelAnimationFrame(frame); observer.disconnect();
      modelsRef.current = null;
      disposeArtObject(scene);
      light.shadow.dispose();
      renderer.dispose();
    };
  }, [themeLevel]);

  useEffect(() => {
    const models = modelsRef.current;
    if (!models) return;
    models.treat.setVisualState({ stage, enabled });
    models.watcher.setVisualState({ detected });
    models.hourglass.setVisualState({ visible: itemsVisible });
    models.cloak.setVisualState({ visible: itemsVisible });
  }, [stage, enabled, detected, itemsVisible]);

  useEffect(() => () => { soundRef.current?.pause(); }, []);
  const chooseStage = (next) => {
    // Sound is a local user-triggered specimen effect, never a game event.
    if (enabled && stage === 2 && next === 3) {
      soundRef.current ??= new Audio('/assets/sounds/sfx/clear_fanfare.mp3');
      soundRef.current.currentTime = 0;
      soundRef.current.volume = 0.35;
      soundRef.current.play().catch(() => {});
    }
    setStage(next);
  };
  const reset = () => {
    setStage(0); setEnabled(true); setDetected(false); setItemsVisible(true);
    if (soundRef.current) { soundRef.current.pause(); soundRef.current.currentTime = 0; }
  };
  return <section className="art-prop-preview" aria-label="미연결 상호작용 아트 샘플">
    <div className="art-prop-preview__heading">
      <strong>미연결 아트 샘플 · 실제 맵 배치 아님</strong>
      <span>트릿하우스 · 파수꾼 · 모래시계 · 투명망토</span>
    </div>
    <p>현재 설정에 없는 개체를 독립 전시합니다. 아래 버튼은 외형만 바꾸며, 게임 판정·시간·로봇에는 영향을 주지 않습니다.</p>
    <div className="art-prop-preview__canvas-wrap">
      <canvas ref={canvasRef} aria-label="트릿하우스, 파수꾼, 모래시계와 투명망토 3D 아트 미리보기" />
      {renderError && <p role="alert" className="art-prop-preview__error">{renderError}</p>}
    </div>
    <div className="art-prop-preview__controls">
      <div className="art-prop-preview__stages" role="group" aria-label="트릿 램프 외형 단계">
        <span>램프</span>
        {[0, 1, 2, 3].map(value => <button type="button" key={value} aria-pressed={enabled && stage === value} disabled={!enabled} onClick={() => chooseStage(value)}>{value === 0 ? '대기' : `${value} / 3`}</button>)}
      </div>
      <label><input type="checkbox" checked={enabled} onChange={event => { setEnabled(event.target.checked); setStage(0); }} />패드 켜기</label>
      <label><input type="checkbox" checked={detected} onChange={event => setDetected(event.target.checked)} />전체 감지 외형 샘플</label>
      <label><input type="checkbox" checked={itemsVisible} onChange={event => setItemsVisible(event.target.checked)} />아이템 보이기</label>
      <button type="button" onClick={reset}>샘플 초기화</button>
    </div>
    <p className="art-prop-preview__note" aria-live="polite">램프 {enabled ? stage : 0}/3 · 창문 {enabled && stage === 3 ? '켜짐' : '꺼짐'} · 부채꼴은 전시용 크기입니다. 실제 존의 위치·반경·방향과 아이템 상태는 서버 설정이 제공되면 연결합니다.</p>
  </section>;
}
