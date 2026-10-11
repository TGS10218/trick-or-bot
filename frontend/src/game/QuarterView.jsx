import React, { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { unpackOcc } from './geometry.js';
import { toWorld, yawToRotY } from './quarterProjection.js';
import './game.css';

// 쿼터뷰 카메라 설정. 호박 기준 어디에 둘지(m)와 따라가는 부드러움
const CAM_OFFSET = new THREE.Vector3(0, 2.2, 1.8);   // (동서, 높이, 남쪽으로 떨어진 거리) → 약 50° 내려다봄
const LOOK_OFFSET = new THREE.Vector3(0, 0.15, 0);   // 호박 발밑이 아니라 몸통쯤을 바라봄
const CAM_TAU = 0.25;                                 // 클수록 천천히 따라옴 (초)
const GATE_W = 0.5, GATE_H = 0.4;                     // 탈출문 폭·높이 (m, 보기용 값)

// 조명 설정 (부우 손전등이 보일 정도로만 살짝 어둡게)
const AMBIENT = 0.2;                                  // 조도1_전체 밝기 (원래 0.7)
const MOON = 0.2;                                     // 조도2_위에서 비추는 빛 (원래 1.0)
const FLASH_COLOR = 0xffd27a;                         // 손전등 빛 색 (따뜻한 노랑)
const FLASH_ANGLE = 60;                               // 손전등 중심각 (도)
const FLASH_POWER = 30;                                // 손전등 밝기
const FLASH_RANGE = 50;                                // 손전등 빛이 닿는 최대 거리 (m)

// 판정은 서버가 한다. 여기서는 서버가 알려준 상태(collected, gate)를 그대로 그리기만 한다
export default function QuarterView({ session, pose, boo, collected, gate, gateProgress }) {
  const canvasRef = useRef(null);
  const modelsRef = useRef(null);

  useEffect(() => {
    if (!session) return;
    const canvas = canvasRef.current;

    // 1. 빈 공간, 카메라, 화면에 그려주는 도구, 조명
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0d0b14);
    const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;                    // 손전등 빛이 벽에 막히도록 그림자 사용
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    scene.add(new THREE.AmbientLight(0xffffff, AMBIENT));
    const moon = new THREE.DirectionalLight(0xffffff, MOON);
    moon.position.set(3, 8, 4);
    scene.add(moon);

    // 2. 지도 → 벽 (테스트용: 벽 칸마다 작은 상자 1개. 나중에 합쳐서 가볍게 만들 예정)
    const m = session.map;
    const occ = unpackOcc(m);
    const wallGeo = new THREE.BoxGeometry(m.res, 0.3, m.res);
    const wallMat = new THREE.MeshStandardMaterial({ color: 0xc8a165 });   // 골판지 색
    for (let r = 0; r < m.h; r++) {
      for (let c = 0; c < m.w; c++) {
        if (!occ[r * m.w + c]) continue;
        const x = m.ox + (c + 0.5) * m.res;
        const y = m.oy + (m.h - r - 0.5) * m.res;
        const wall = new THREE.Mesh(wallGeo, wallMat);
        wall.position.copy(toWorld(x, y, 0.15));
        wall.castShadow = true;                           // 벽이 손전등 빛을 막음
        wall.receiveShadow = true;
        scene.add(wall);
      }
    }

    // 바닥
    const cx = m.ox + (m.w * m.res) / 2, cy = m.oy + (m.h * m.res) / 2;
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(m.w * m.res, m.h * m.res),
                                 new THREE.MeshStandardMaterial({ color: 0x2a2233 }));
    floor.rotation.x = -Math.PI / 2;
    floor.position.copy(toWorld(cx, cy, 0));
    floor.receiveShadow = true;                           // 바닥에 빛과 그림자가 맺힘
    scene.add(floor);

    // 사탕 = 분홍 공. id별로 보관해서 먹은 사탕만 숨긴다
    const candyMat = new THREE.MeshStandardMaterial({ color: 0xff5fa2, emissive: 0x551133 });
    const candies = new Map();
    for (const cd of session.candies) {
      const candy = new THREE.Mesh(new THREE.SphereGeometry(0.08, 20, 14), candyMat);
      candy.position.copy(toWorld(cd.x, cd.y, 0.12));
      scene.add(candy);
      candies.set(cd.id, candy);
    }

    // 탈출문: 기둥 2개 + 위쪽 막대 + 경첩으로 열리는 문짝. yaw = 문이 바라보는 방향(문 앞 구역 쪽)
    const g = session.gate;
    const gateYaw = g.yaw ?? 0;
    const { group: gateGroup, pivot: doorPivot, door } = createGateModel();
    gateGroup.position.copy(toWorld(g.x, g.y, 0));
    gateGroup.rotation.y = yawToRotY(gateYaw);
    scene.add(gateGroup);

    // 문 앞 구역: 바닥의 보라색 고리 + 기다린 만큼 커지는 노란 원 (사탕을 다 모으고 문이 닫혀 있을 때만)
    const fx = g.x + (g.front ?? 0) * Math.cos(gateYaw), fy = g.y + (g.front ?? 0) * Math.sin(gateYaw);
    const zoneR = g.zoneR ?? 0.3;
    const zone = new THREE.Mesh(new THREE.RingGeometry(zoneR * 0.85, zoneR, 48),
      new THREE.MeshBasicMaterial({ color: 0xbe78ff, transparent: true, opacity: 0.85, side: THREE.DoubleSide }));
    zone.rotation.x = -Math.PI / 2;
    zone.position.copy(toWorld(fx, fy, 0.01));
    const zoneFill = new THREE.Mesh(new THREE.CircleGeometry(zoneR * 0.85, 48),
      new THREE.MeshBasicMaterial({ color: 0xffc56b, transparent: true, opacity: 0.5, side: THREE.DoubleSide }));
    zoneFill.rotation.x = -Math.PI / 2;
    zoneFill.position.copy(toWorld(fx, fy, 0.012));
    zoneFill.scale.setScalar(0.001);
    zone.visible = zoneFill.visible = false;
    scene.add(zone, zoneFill);

    // 호박·유령 (위치를 받기 전까지는 숨겨둠)
    const pumpkin = createPumpkinModel();
    const booModel = createBooModel();
    pumpkin.visible = false;
    booModel.visible = false;
    scene.add(pumpkin, booModel);
    const models = { pumpkin, boo: booModel, candies, zone, zoneFill, doorOpen: 0, doorTarget: 0 };
    modelsRef.current = models;

    // 3. 카메라: 호박 위치가 오기 전에는 지도 전체를 보여줌
    const center = toWorld(cx, cy, 0);
    camera.position.set(center.x, 6, center.z + 5);
    camera.lookAt(center);
    const camLook = new THREE.Vector3();   // 카메라가 바라보는 점 (부드럽게 이동)
    let camFollowing = false;              // 호박을 처음 찾았는지

    // 화면 크기 맞추기
    const resize = () => {
      renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
      camera.aspect = canvas.clientWidth / canvas.clientHeight;
      camera.updateProjectionMatrix();
    };
    window.addEventListener('resize', resize);
    resize();

    // 매 프레임: 카메라 따라가기, 문 열림 애니메이션, 사탕 둥실거림 → 그리기
    const want = new THREE.Vector3();
    const look = new THREE.Vector3();
    let id, last = performance.now();
    const loop = (now) => {
      const dt = Math.min(0.1, (now - last) / 1000);   // 지난 프레임 이후 흐른 시간(초)
      last = now;

      if (pumpkin.visible) {
        // 호박 "위치"만 사용. rotation은 쓰지 않으므로 제자리 회전에 카메라가 따라 돌지 않는다
        want.copy(pumpkin.position).add(CAM_OFFSET);
        look.copy(pumpkin.position).add(LOOK_OFFSET);
        if (!camFollowing) {                             // 처음엔 바로 그 자리로
          camera.position.copy(want);
          camLook.copy(look);
          camFollowing = true;
        } else {                                         // 이후엔 부드럽게 따라감
          const a = 1 - Math.exp(-dt / CAM_TAU);
          camera.position.lerp(want, a);
          camLook.lerp(look, a);
        }
        camera.lookAt(camLook);
      }

      // 문: 서버가 열렸다고 하면(doorTarget = 1) 약 1초 동안 열리고 주황빛이 남
      models.doorOpen += (models.doorTarget - models.doorOpen) * (1 - Math.exp(-dt / 0.3));
      doorPivot.rotation.y = (Math.PI / 2) * models.doorOpen;
      door.material.emissive.setRGB(0.9 * models.doorOpen, 0.45 * models.doorOpen, 0);

      // 사탕: 살짝 위아래로 둥실
      let i = 0;
      for (const c of candies.values()) c.position.y = 0.12 + 0.03 * Math.sin(now / 400 + i++ * 2);

      renderer.render(scene, camera);
      id = requestAnimationFrame(loop);
    };
    id = requestAnimationFrame(loop);

    // 화면을 떠날 때 정리
    return () => {
      modelsRef.current = null;
      cancelAnimationFrame(id);
      window.removeEventListener('resize', resize);
      scene.traverse((o) => {
        o.geometry?.dispose();
        o.material?.dispose();
        if (o.isLight) o.dispose?.();                    // 손전등 그림자 자원 해제
      });
      renderer.dispose();
    };
  }, [session]);

  // 서버가 보낸 값이 바뀔 때마다: 캐릭터 위치, 먹은 사탕, 문 상태, 문 앞 구역 표시를 반영
  useEffect(() => {
    const md = modelsRef.current;
    if (!md) return;
    place(md.pumpkin, pose);
    place(md.boo, boo);

    const got = new Set(collected ?? []);                                      // 서버가 판정한 먹은 사탕
    for (const [cid, mesh] of md.candies) mesh.visible = !got.has(cid);
    const opened = gate?.op != null;                                           // 서버가 판정한 문 열림
    md.doorTarget = opened ? 1 : 0;
    const allCollected = md.candies.size > 0 && got.size >= md.candies.size;
    md.zone.visible = md.zoneFill.visible = allCollected && !opened;           // 문 앞 구역
    md.zoneFill.scale.setScalar(Math.max(0.001, gateProgress ?? 0));
  }, [pose, boo, collected, gate, gateProgress, session]);

  return <canvas ref={canvasRef} className="pr-quarter" />;
}

// 위치 [x, y, yaw]에 모델을 놓는다. 위치를 모르면 숨긴다
function place(model, p) {
  if (!p) { model.visible = false; return; }
  model.position.copy(toWorld(p[0], p[1], 0));
  model.rotation.y = yawToRotY(p[2]);
  model.visible = true;
}

// 탈출문 모델. 앞쪽(+X)이 문 앞 구역 방향, 문짝은 Z축으로 펼쳐지고 경첩(pivot)을 돌려 앞쪽으로 열린다
function createGateModel() {
  const group = new THREE.Group();
  const frameMat = new THREE.MeshStandardMaterial({ color: 0x4a2a5a });
  const postGeo = new THREE.BoxGeometry(0.05, GATE_H, 0.05);
  const postL = new THREE.Mesh(postGeo, frameMat);
  const postR = new THREE.Mesh(postGeo, frameMat);
  postL.position.set(0, GATE_H / 2, -GATE_W / 2 - 0.025);
  postR.position.set(0, GATE_H / 2, GATE_W / 2 + 0.025);
  const lintel = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.05, GATE_W + 0.1), frameMat);
  lintel.position.set(0, GATE_H + 0.025, 0);
  const pivot = new THREE.Group();
  pivot.position.set(0, 0, -GATE_W / 2);
  const door = new THREE.Mesh(new THREE.BoxGeometry(0.03, GATE_H, GATE_W),
                              new THREE.MeshStandardMaterial({ color: 0x7c3aed, emissive: 0x000000 }));
  door.position.set(0, GATE_H / 2, GATE_W / 2);
  pivot.add(door);
  group.add(postL, postR, lintel, pivot);
  return { group, pivot, door };
}

// 로봇 받침 (실제 TurtleBot4 크기 비슷하게, 지름 약 0.34m)
function robotBase() {
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.17, 0.17, 0.06, 32),
                              new THREE.MeshStandardMaterial({ color: 0x333333 }));
  base.position.y = 0.03;
  base.castShadow = true;
  return base;
}

// 얼굴은 +X 쪽에 둔다 (yaw 0 = 지도 오른쪽을 봄)
function createPumpkinModel() {
  const g = new THREE.Group();
  const black = new THREE.MeshBasicMaterial({ color: 0x1a0b00 });
  const body = new THREE.Mesh(new THREE.SphereGeometry(0.13, 32, 20),
                              new THREE.MeshStandardMaterial({ 
                                color: 0xff7a00,
                                emissive: 0xff5a00,        // 스스로 내는 빛 색
                                emissiveIntensity: 0.6,    // 0 = 안 빛남, 1 이상 = 강하게
                              }));
  body.scale.y = 0.85;                       // 살짝 납작한 호박
  body.position.y = 0.17;
  body.castShadow = true;
  const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.02, 0.06),
                              new THREE.MeshStandardMaterial({ color: 0x3f6b2a }));
  stem.position.y = 0.30;
  const eyeL = new THREE.Mesh(new THREE.SphereGeometry(0.022), black);
  const eyeR = eyeL.clone();
  eyeL.position.set(0.115, 0.20, 0.045);
  eyeR.position.set(0.115, 0.20, -0.045);
  const mouth = new THREE.Mesh(new THREE.BoxGeometry(0.01, 0.02, 0.08), black);
  mouth.position.set(0.13, 0.14, 0);         // 몸통 표면 밖으로 살짝 나오게
  g.add(robotBase(), body, stem, eyeL, eyeR, mouth);
  return g;
}

// 부우: 흰 유령 + 오른손에 든 손전등. 얼굴·손전등 모두 +X(바라보는 방향)를 향한다
//   (+X를 볼 때 오른쪽 = +Z)
function createBooModel() {
  const g = new THREE.Group();
  const white = new THREE.MeshStandardMaterial({ color: 0xf4f4ff });
  const black = new THREE.MeshBasicMaterial({ color: 0x111111 });
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.12, 32, 20), white);
  head.position.y = 0.28;
  head.castShadow = true;
  const body = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.14, 0.2, 32, 1, true), white);
  body.position.y = 0.18;
  body.castShadow = true;
  const eyeL = new THREE.Mesh(new THREE.SphereGeometry(0.02), black);
  const eyeR = eyeL.clone();
  eyeL.position.set(0.105, 0.30, 0.04);
  eyeR.position.set(0.105, 0.30, -0.04);

  // 오른팔(짧은 원기둥)과 손
  const arm = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.025, 0.12, 12), white);
  arm.position.set(0.05, 0.2, 0.14);
  arm.rotation.z = -Math.PI / 2.6;           // 앞으로 내민 팔
  const hand = new THREE.Mesh(new THREE.SphereGeometry(0.035, 16, 12), white);
  hand.position.set(0.11, 0.18, 0.14);

  // 손전등: 회색 몸통(앞쪽 +X를 향하게 눕힘) + 노랗게 빛나는 렌즈
  const flashBody = new THREE.Mesh(new THREE.CylinderGeometry(0.018, 0.022, 0.1, 16),
                                   new THREE.MeshStandardMaterial({ color: 0x555566, metalness: 0.6, roughness: 0.4 }));
  flashBody.rotation.z = -Math.PI / 2;       // 원기둥은 원래 위(+Y)를 향하므로 앞(+X)으로 눕힘
  flashBody.position.set(0.15, 0.18, 0.14);
  const lens = new THREE.Mesh(new THREE.CircleGeometry(0.02, 16),
                              new THREE.MeshBasicMaterial({ color: 0xfff1b0 }));
  lens.rotation.y = Math.PI / 2;             // 원판이 앞(+X)을 보게
  lens.position.set(0.201, 0.18, 0.14);

  // 손전등 빛: 렌즈에서 앞쪽으로 뻗는 부채꼴(원뿔) 빛. 가까울수록 밝고 멀수록 연해짐, 벽에 막힘
  const flash = new THREE.SpotLight(FLASH_COLOR, FLASH_POWER, FLASH_RANGE,
                                    THREE.MathUtils.degToRad(FLASH_ANGLE / 2), 0.45, 1.6);
  flash.position.set(0.21, 0.18, 0.14);
  flash.target.position.set(0.75, 0, 0.14);  // 앞쪽 바닥을 향해 (부우 가까이 비춤)
  flash.castShadow = true;
  flash.shadow.mapSize.set(1024, 1024);
  flash.shadow.camera.near = 0.05;
  flash.shadow.camera.far = FLASH_RANGE;
  flash.shadow.bias = -0.002;

  g.add(robotBase(), body, head, eyeL, eyeR, arm, hand, flashBody, lens, flash, flash.target);
  return g;
}