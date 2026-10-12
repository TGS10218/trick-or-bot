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

// 사탕 크기·높이
const CANDY_SCALE = 0.6;                              // 사탕 길이 약 0.32m → 0.19m
const CANDY_Y = 0.08;                                 // 사탕이 떠 있는 높이 (m)

// 서버가 알려준 상태(collected, gate)를 그대로 그림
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

    // 사탕 = 줄무늬 사탕 3D 모델 + 바닥의 빛나는 링(사탕을 비추는 조명 포함). id별로 보관해서 먹은 사탕만 숨긴다
    const candies = new Map();
    const candyGlows = new Map();
    for (const cd of session.candies) {
      const candy = createCandyModel();
      candy.scale.setScalar(CANDY_SCALE);
      candy.position.copy(toWorld(cd.x, cd.y, CANDY_Y));
      scene.add(candy);
      candies.set(cd.id, candy);

      const glow = createCandyGlow();
      glow.position.copy(toWorld(cd.x, cd.y, 0));
      scene.add(glow);
      candyGlows.set(cd.id, glow);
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
    const models = { pumpkin, boo: booModel, candies, candyGlows, zone, zoneFill, doorOpen: 0, doorTarget: 0 };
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

      // 사탕: 살짝 위아래로 둥실 (작아진 크기에 맞춰 폭도 줄임)
      let i = 0;
      for (const c of candies.values()) c.position.y = CANDY_Y + 0.012 * Math.sin(now / 400 + i++ * 2);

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
        [].concat(o.material ?? []).forEach((mt) => mt.dispose());   // 재질이 배열인 메시(막대사탕)도 처리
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
    for (const [cid, glow] of md.candyGlows) glow.visible = !got.has(cid);    // 사탕 먹으면 링도 사라짐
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

// ---- 공통 재료: 펠트 인형 느낌 ----
//   잔털 무늬(fiber) 텍스처를 색 얼룩·요철(bump)에 함께 쓰고, sheen(천 표면의 보송한 반사광)을 켠다
function makeFiberTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 256;
  const g = c.getContext('2d');
  g.fillStyle = '#eeeeee';
  g.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 9000; i++) {                         // 짧은 잔털을 무작위 방향으로 촘촘히
    const x = Math.random() * 256, y = Math.random() * 256;
    const a = Math.random() * Math.PI * 2, l = 2 + Math.random() * 5;
    const v = 180 + Math.random() * 75;
    g.strokeStyle = `rgba(${v},${v},${v},0.55)`;
    g.lineWidth = 0.6 + Math.random() * 0.8;
    g.beginPath();
    g.moveTo(x, y);
    g.lineTo(x + Math.cos(a) * l, y + Math.sin(a) * l);
    g.stroke();
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(3, 3);                                      // 잔털을 더 잘게
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
const FIBER = makeFiberTexture();
const felt = (color, extra = {}) => new THREE.MeshPhysicalMaterial({
  color, roughness: 1, map: FIBER, bumpMap: FIBER, bumpScale: 0.8,
  sheen: 1, sheenRoughness: 0.8, sheenColor: new THREE.Color(color).lerp(new THREE.Color(0xffffff), 0.7),
  ...extra,
});
const EYE = felt(0x1a1010);                                 // 눈·눈썹·입도 검은 펠트
const CHEEK = felt(0xff9aa8);
function blob(r, mat, sx = 1, sy = 1, sz = 1) {           // 늘린 공 (눈·볼·발·팔)
  const m = new THREE.Mesh(new THREE.SphereGeometry(r, 20, 14), mat);
  m.scale.set(sx, sy, sz);
  return m;
}

// ---- 펌킨: 볼록볼록한 호박 몸통 + 작은 마녀 모자 + 막대사탕. 얼굴은 +X ----
function lollipopTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  g.fillStyle = '#fff4e0';
  g.fillRect(0, 0, 128, 128);
  const cols = ['#ff6fa8', '#b58cff', '#ffb36b'];
  g.lineWidth = 11;
  g.lineCap = 'round';
  for (let i = 0; i < 1440; i += 4) {                      // 4바퀴 소용돌이, 색이 번갈아 바뀜
    const a = (i * Math.PI) / 180;
    g.strokeStyle = cols[Math.floor(i / 120) % cols.length];
    g.beginPath();
    g.arc(64, 64, 4 + (i / 1440) * 56, a, a + 0.12);
    g.stroke();
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

// 호박 몸통 천 무늬: 잔털 + 골마다 세로 바느질 자국 (골 8개 = 텍스처 가로 1/8 간격)
function pumpkinSeamTexture() {
  const c = document.createElement('canvas');
  c.width = 512; c.height = 256;
  const g = c.getContext('2d');
  g.drawImage(FIBER.image, 0, 0, 256, 256);
  g.drawImage(FIBER.image, 256, 0, 256, 256);
  g.strokeStyle = 'rgba(110, 50, 15, 0.85)';               // 진한 실 색 (밝은 색은 주황과 곱해져 안 보임)
  g.lineWidth = 4;
  g.setLineDash([9, 7]);
  for (let k = 0; k <= 8; k++) {
    g.beginPath();
    g.moveTo((k / 8) * 512, 22);
    g.lineTo((k / 8) * 512, 234);
    g.stroke();
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

const PUMPKIN_GLOW_COLOR = 0xff8a20;                        // 호박 빛 색 (주황)
const PUMPKIN_GLOW_POWER = 0.6;                             // 호박 빛 밝기
const PUMPKIN_GLOW_RANGE = 1.0;                             // 호박 빛이 닿는 거리 (m)
const HAT_TILT = 0.32;                                      // 모자 옆으로 기운 각도 (라디안, 약 18°)
const HAT_SCALE = 0.81;                                     // 모자를 몸통 대비 작게 (몸통 지름은 원래 0.26m 유지)

function createPumpkinModel() {
  const g = new THREE.Group();
  const orange = felt(0xf0821e, { emissive: 0x5a2400, emissiveIntensity: 0.25 });

  // 몸통: 세로로 볼록볼록한 덩어리 8개. 골(바느질 자리)은 깊게 들어가고 덩어리 가운데는 둥글게 부풂
  const R = 0.13, CY = 0.17;
  const bodyGeo = new THREE.SphereGeometry(R, 96, 48);
  const p = bodyGeo.attributes.position;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), y = p.getY(i), z = p.getZ(i);
    const lobe = Math.pow(Math.abs(Math.sin(4 * Math.atan2(z, x))), 0.6);   // 골 = 0, 덩어리 가운데 = 1
    const k = 0.84 + 0.16 * lobe + 0.16 * (1 - lobe) * (y / R) ** 2;        // 위·아래 끝으로 갈수록 골이 얕아짐
    const dip = 1 - 0.25 * Math.exp(-((x * x + z * z) / (R * R)) * 12);      // 꼭지 자리(위·아래 가운데)를 오목하게
    p.setXYZ(i, x * k, y * 0.85 * dip, z * k);
  }
  bodyGeo.computeVertexNormals();
  const body = new THREE.Mesh(bodyGeo, felt(0xf0821e, { map: pumpkinSeamTexture(), emissive: 0xff6a10, emissiveIntensity: 0.35 }));   // 스스로 은은하게 빛남
  body.position.y = CY;
  body.castShadow = true;

  // 얼굴: 세로로 긴 단추 눈 + 하이라이트, 분홍 볼 (입 없음)
  const face = new THREE.Group();
  const eyeL = blob(0.02, EYE, 0.6, 1.3, 1), eyeR = eyeL.clone();
  eyeL.position.set(0.118, 0.195, 0.045);
  eyeR.position.set(0.118, 0.195, -0.045);
  // 눈 하이라이트: 튀어나온 공 대신 눈 표면에 붙인 납작한 흰 원판
  const shine = new THREE.Mesh(new THREE.CircleGeometry(0.0055, 16),
                               felt(0xffffff, { emissive: 0xffffff, emissiveIntensity: 0.6 }));
  shine.rotation.y = Math.PI / 2;                          // 앞(+X)을 보게
  shine.scale.set(1, 1.2, 1);                              // 살짝 세로로 긴 반짝임
  const shineL = shine.clone(), shineR = shine.clone();
  shineL.position.set(0.1292, 0.205, 0.04);                // 눈 앞면(약 0.129m)에 거의 붙임
  shineR.position.set(0.1292, 0.205, -0.05);
  const cheekL = blob(0.02, CHEEK, 0.4, 0.7, 1), cheekR = cheekL.clone();
  cheekL.position.set(0.105, 0.16, 0.08);
  cheekR.position.set(0.105, 0.16, -0.08);
  face.add(eyeL, eyeR, shineL, shineR, cheekL, cheekR);

  // 갈색 발 두 개
  const brown = felt(0x6b3a1e);
  const footL = blob(0.03, brown, 1.4, 0.7, 1), footR = footL.clone();
  footL.position.set(0.03, 0.04, 0.06);
  footR.position.set(-0.01, 0.04, -0.06);

  // 마녀 모자: 챙 + 끝이 뒤로 휜 고깔 + 빨간 띠 + 금색 버클 + 초록 꼭지 (사진처럼 몸통보다 작게)
  const hat = new THREE.Group();
  const purple = felt(0x5b2a8c, { emissive: 0x1a0830, emissiveIntensity: 0.4 });
  const brim = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.14, 0.01, 40), purple);
  const coneGeo = new THREE.ConeGeometry(0.065, 0.1, 32, 8);
  const cp = coneGeo.attributes.position;
  for (let i = 0; i < cp.count; i++) {
    const t = (cp.getY(i) + 0.05) / 0.1;                   // 0 = 밑, 1 = 끝
    cp.setX(i, cp.getX(i) - 0.035 * t * t);                // 끝으로 갈수록 뒤(-X)로 휨
  }
  coneGeo.computeVertexNormals();
  const cone = new THREE.Mesh(coneGeo, purple);
  cone.position.y = 0.055;
  const band = new THREE.Mesh(new THREE.CylinderGeometry(0.063, 0.066, 0.018, 32), felt(0xe0453a));
  band.position.y = 0.014;
  const buckle = new THREE.Mesh(new THREE.BoxGeometry(0.006, 0.022, 0.026),
                                felt(0xf2b632));
  buckle.position.set(0.065, 0.014, 0);
  const leaf = blob(0.018, felt(0x5c9a3a), 1, 0.6, 1.4);
  leaf.position.set(-0.015, 0.03, -0.07);
  leaf.rotation.x = 0.6;
  brim.castShadow = cone.castShadow = true;
  hat.add(brim, cone, band, buckle, leaf);
  hat.scale.setScalar(HAT_SCALE);
  // 사진처럼 삐딱하게: 펌킨 오른쪽(+Z, 정면에서 보면 왼쪽)으로 기울이고 살짝 뒤로 젖혀 씀
  hat.position.set(-0.005, 0.262, 0.025);                  // 기운 쪽으로 조금 밀어서 몸통에 걸치게
  hat.rotation.set(HAT_TILT, 0, -0.12);

  // 오른손(+Z)에 든 작은 막대사탕
  const arm = blob(0.03, orange, 1, 1.2, 1);
  arm.position.set(0.09, 0.14, 0.1);
  const stick = new THREE.Mesh(new THREE.CylinderGeometry(0.0025, 0.0025, 0.05, 8), felt(0xfaf3e8));
  stick.position.set(0.11, 0.165, 0.11);                   // 손(0.14m)에서 위로 0.19m까지
  const pop = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.015, 0.008, 32),
    [felt(0xff9ec4), felt(0xffffff, { map: lollipopTexture() }), felt(0xffffff, { map: lollipopTexture() })]);
  pop.rotation.z = Math.PI / 2;                            // 소용돌이 면이 앞(+X)을 보게
  pop.position.set(0.115, 0.2, 0.11);                     // 막대 끝에 붙은 사탕

  // 호박 빛: 몸통 안쪽에서 주황빛이 퍼져 주변 바닥·벽을 비춤 (몸통 자체 발광은 emissive)
  const glow = new THREE.PointLight(PUMPKIN_GLOW_COLOR, PUMPKIN_GLOW_POWER, PUMPKIN_GLOW_RANGE, 2);
  glow.position.y = CY;

  g.add(body, face, footL, footR, arm, stick, pop, hat, glow);
  return g;
}

// ---- 부우: 몽실한 유령 + 화난 눈썹 + 오른손 손전등. 얼굴·손전등은 +X ----
//   (+X를 볼 때 오른쪽 = +Z)
const BOO_FIT = 0.93;                                       // 몸통 지름 0.30m → 0.28m (원래 부우 크기)
const BOO_GLOW_COLOR = 0xe8ecff;                            // 부우 빛 색 (살짝 푸른 흰색)
const BOO_GLOW_POWER = 0.6;                                 // 부우 빛 밝기 (호박과 같은 값)
const BOO_GLOW_RANGE = 1.0;                                 // 부우 빛이 닿는 거리 (m)

function createBooModel() {
  const g = new THREE.Group();
  const white = felt(0xf6f4ff, { emissive: 0xdfe4ff, emissiveIntensity: 0.35 });   // 스스로 은은하게 하얗게 빛남

  // 몸통: 위는 둥글고 아래는 통통하게 퍼졌다가 오므라드는 유령 (회전체)
  const prof = [[0, 0.05], [0.07, 0.06], [0.12, 0.09], [0.15, 0.14], [0.15, 0.2], [0.14, 0.26],
                [0.12, 0.32], [0.085, 0.37], [0.04, 0.395], [0, 0.4]].map(([r, y]) => new THREE.Vector2(r, y));
  const bodyGeo = new THREE.LatheGeometry(new THREE.SplineCurve(prof).getPoints(40), 48);
  const body = new THREE.Mesh(bodyGeo, white);
  body.castShadow = true;

  // 얼굴: 화난 눈 + 화난 눈썹 + 분홍 볼 + 작은 입
  const eyeL = blob(0.018, EYE, 0.6, 1.2, 1), eyeR = eyeL.clone();
  eyeL.position.set(0.138, 0.27, 0.045);
  eyeR.position.set(0.138, 0.27, -0.045);
  const browGeo = new THREE.BoxGeometry(0.006, 0.008, 0.04);
  const browL = new THREE.Mesh(browGeo, EYE), browR = browL.clone();
  browL.position.set(0.14, 0.298, 0.045);
  browR.position.set(0.14, 0.298, -0.045);
  browL.rotation.x = -0.5;                                 // 바깥쪽은 올라가고 안쪽(코 쪽)은 내려가는 화난 눈썹
  browR.rotation.x = 0.5;
  const cheekL = blob(0.02, CHEEK, 0.4, 0.7, 1), cheekR = cheekL.clone();
  cheekL.position.set(0.135, 0.24, 0.085);
  cheekR.position.set(0.135, 0.24, -0.085);
  const mouth = new THREE.Mesh(new THREE.TorusGeometry(0.01, 0.0025, 8, 16, Math.PI), EYE);
  mouth.rotation.set(0, Math.PI / 2, Math.PI);             // 아래로 볼록한 미소
  mouth.position.set(0.149, 0.245, 0);

  // 왼팔(-Z)은 몸에 붙인 작은 손, 오른손(+Z)은 손전등을 쥔 손 (예전과 같은 위치)
  const armL = blob(0.035, white, 1.3, 0.9, 0.9);
  armL.position.set(0.02, 0.19, -0.15);
  const hand = blob(0.035, white);
  hand.position.set(0.11, 0.18, 0.14);

  // 손전등: 회색 몸통(앞쪽 +X를 향하게 눕힘) + 노랗게 빛나는 렌즈  ── 예전 코드 그대로
  const flashBody = new THREE.Mesh(new THREE.CylinderGeometry(0.018, 0.022, 0.1, 16),
                                   new THREE.MeshStandardMaterial({ color: 0x555566, metalness: 0.6, roughness: 0.4 }));
  flashBody.rotation.z = -Math.PI / 2;       // 원기둥은 원래 위(+Y)를 향하므로 앞(+X)으로 눕힘
  flashBody.position.set(0.15, 0.18, 0.14);
  const lens = new THREE.Mesh(new THREE.CircleGeometry(0.02, 16),
                              new THREE.MeshBasicMaterial({ color: 0xfff1b0 }));
  lens.rotation.y = Math.PI / 2;             // 원판이 앞(+X)을 보게
  lens.position.set(0.201, 0.18, 0.14);

  // 손전등 빛: 렌즈에서 앞쪽으로 뻗는 부채꼴(원뿔) 빛. 가까울수록 밝고 멀수록 연해짐, 벽에 막힘  ── 예전 코드 그대로
  const flash = new THREE.SpotLight(FLASH_COLOR, FLASH_POWER, FLASH_RANGE,
                                    THREE.MathUtils.degToRad(FLASH_ANGLE / 2), 0.45, 1.6);
  flash.position.set(0.21, 0.18, 0.14);
  flash.target.position.set(0.75, 0, 0.14);  // 앞쪽 바닥을 향해 (부우 가까이 비춤)
  flash.castShadow = true;
  flash.shadow.mapSize.set(1024, 1024);
  flash.shadow.camera.near = 0.05;
  flash.shadow.camera.far = FLASH_RANGE;
  flash.shadow.bias = -0.002;

  // 몸·얼굴은 가로(지도 x·y)만 0.93배 → 몸통 지름을 원래 부우(0.28m)에 맞춤. 몸 아래쪽은 바닥에서 5cm 떠 있음
  const ghost = new THREE.Group();
  ghost.add(body, eyeL, eyeR, browL, browR, cheekL, cheekR, mouth, armL);
  ghost.scale.set(BOO_FIT, 1, BOO_FIT);
  // 부우 빛: 몸 안쪽에서 흰빛이 퍼져 주변 바닥·벽을 비춤 (손전등과는 별개)
  const glow = new THREE.PointLight(BOO_GLOW_COLOR, BOO_GLOW_POWER, BOO_GLOW_RANGE, 2);
  glow.position.y = 0.22;                    // 몸통 가운데쯤

  g.add(ghost, hand, flashBody, lens, flash, flash.target, glow);   // 손전등 쥔 손은 손전등 위치 그대로
  return g;
}

// 사탕: 주황·크림 줄무늬 타원 몸통 + 양쪽 보라색 포장지. 긴 쪽이 X축
const CANDY_ORANGE = '#f27a1a', CANDY_CREAM = '#f9dc92';
const WRAP_OUT = 0xc79be6, WRAP_IN = 0x7a2f93, KNOT = 0x6c2685;

let stripeTex = null;
function candyStripes() {
  if (stripeTex) return stripeTex;
  const c = document.createElement('canvas');
  c.width = 256; c.height = 128;
  const g = c.getContext('2d');
  g.fillStyle = CANDY_CREAM;
  g.fillRect(0, 0, 256, 128);
  g.fillStyle = CANDY_ORANGE;
  // 비스듬한 줄 4개: 둥근 몸통을 돌아가며 나선 무늬가 된다
  for (let k = -1; k < 5; k++) {
    const x = k * 64;
    g.beginPath();
    g.moveTo(x, 0); g.lineTo(x + 32, 0); g.lineTo(x + 32 + 64, 128); g.lineTo(x + 64, 128);
    g.closePath(); g.fill();
  }
  // 줄무늬 경계를 따라 바느질 자국 + 펠트 잔털 무늬를 곱해서 천 느낌
  g.strokeStyle = 'rgba(150, 70, 10, 0.8)';
  g.lineWidth = 2;
  g.setLineDash([5, 4]);
  for (let k = -1; k < 5; k++) {
    for (const off of [0, 32]) {
      const x = k * 64 + off;
      g.beginPath(); g.moveTo(x, 0); g.lineTo(x + 64, 128); g.stroke();
    }
  }
  g.setLineDash([]);
  g.globalCompositeOperation = 'multiply';
  g.drawImage(FIBER.image, 0, 0, 256, 128);
  g.globalCompositeOperation = 'source-over';
  stripeTex = new THREE.CanvasTexture(c);
  stripeTex.colorSpace = THREE.SRGBColorSpace;
  return stripeTex;
}

// 포장지 한쪽: 꼭짓점이 몸통 쪽, 넓은 입구는 바깥쪽. 입구 가장자리를 물결 모양으로 주름 잡는다
function candyWrapper(side) {
  const h = 0.055, r = 0.08;
  const geo = new THREE.ConeGeometry(r, h, 48, 6, true);
  const pos = geo.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
    const t = (h / 2 - y) / h;                      // 0 = 꼭짓점, 1 = 입구
    const a = Math.atan2(z, x);
    const k = 1 + 0.16 * t * t * Math.sin(5 * a);   // 입구로 갈수록 크게 주름
    pos.setXYZ(i, x * k, y + 0.01 * t * t * Math.cos(5 * a), z * k);
  }
  geo.computeVertexNormals();
  const outer = new THREE.Mesh(geo, felt(WRAP_OUT, { side: THREE.FrontSide }));
  const inner = new THREE.Mesh(geo, felt(WRAP_IN, { side: THREE.BackSide }));
  const w = new THREE.Group();
  w.add(outer, inner);
  w.rotation.z = side > 0 ? Math.PI / 2 : -Math.PI / 2;   // 원뿔 꼭짓점(+Y)이 몸통 쪽을 보게
  w.position.x = side * (0.088 + h / 2);
  outer.castShadow = true;
  return w;
}

function createCandyModel() {
  const g = new THREE.Group();
  const bodyGeo = new THREE.SphereGeometry(0.06, 96, 48);
  // 줄무늬(바느질 자리)마다 볼록볼록: 바느질 선 = 오목, 줄 가운데 = 볼록 (호박과 같은 방식)
  const bp = bodyGeo.attributes.position, buv = bodyGeo.attributes.uv;
  for (let i = 0; i < bp.count; i++) {
    const x = bp.getX(i), y = bp.getY(i), z = bp.getZ(i);
    const s = (256 * buv.getX(i) - 64 * (1 - buv.getY(i))) / 32;   // 텍스처 줄무늬 좌표: 정수 = 바느질 선
    const lobe = Math.pow(Math.abs(Math.sin(Math.PI * s)), 0.6);    // 바느질 선 = 0, 줄 가운데 = 1
    const k = 0.86 + 0.14 * lobe + 0.14 * (1 - lobe) * (y / 0.06) ** 2;   // 양 끝(매듭 쪽)으로 갈수록 얕게
    bp.setXYZ(i, x * k, y, z * k);
  }
  bodyGeo.computeVertexNormals();
  bodyGeo.rotateZ(Math.PI / 2);                     // 극을 X축 양끝으로 → 줄무늬가 긴 축을 감고 돈다
  const body = new THREE.Mesh(bodyGeo, felt(0xffffff, {
    map: candyStripes(),                            // 줄무늬 + 바느질 + 잔털 (색은 텍스처가 정함)
    sheenColor: new THREE.Color(0xffb070), sheenRoughness: 0.9,   // 흰 반사광이면 색이 바래 보여서 주황빛으로
    emissive: 0xff8a2a, emissiveIntensity: 0.12,   // 어두운 맵에서도 보이게 살짝 발광
  }));
  body.scale.set(1.35, 1, 1);                       // 달걀처럼 길쭉하게
  body.castShadow = true;

  // 몸통 양끝을 묶은 매듭
  const knotMat = felt(KNOT);
  const knotGeo = new THREE.CylinderGeometry(0.018, 0.022, 0.03, 20);
  knotGeo.rotateZ(Math.PI / 2);
  const knotL = new THREE.Mesh(knotGeo, knotMat), knotR = new THREE.Mesh(knotGeo, knotMat);
  knotL.position.x = -0.08; knotR.position.x = 0.08;

  g.add(body, knotL, knotR, candyWrapper(1), candyWrapper(-1));
  return g;
}

// 사탕 밑 바닥 빛 링: 안쪽은 비고 테두리만 밝게 빛나는 고리 (가장자리는 부드럽게 번짐)
let ringTex = null;
function candyRingTexture() {
  if (ringTex) return ringTex;
  const c = document.createElement('canvas');
  c.width = c.height = 256;
  const g = c.getContext('2d');
  const grad = g.createRadialGradient(128, 128, 0, 128, 128, 128);
  grad.addColorStop(0.00, 'rgba(255, 200, 60, 0.10)');   // 링 안쪽은 아주 옅게
  grad.addColorStop(0.50, 'rgba(255, 200, 60, 0.12)');
  grad.addColorStop(0.66, 'rgba(255, 215, 90, 0.75)');   // 링 안쪽 번짐
  grad.addColorStop(0.74, 'rgba(255, 245, 190, 1.00)');  // 링 가장 밝은 선
  grad.addColorStop(0.82, 'rgba(255, 200, 60, 0.55)');   // 링 바깥 번짐
  grad.addColorStop(1.00, 'rgba(255, 170, 0, 0.00)');
  g.fillStyle = grad;
  g.fillRect(0, 0, 256, 256);
  ringTex = new THREE.CanvasTexture(c);
  ringTex.colorSpace = THREE.SRGBColorSpace;
  return ringTex;
}

// 바닥 링 + 사탕을 위에서 비추는 노란 조명. 한 그룹이라 visible 하나로 같이 숨겨진다
function createCandyGlow() {
  const g = new THREE.Group();
  const ring = new THREE.Mesh(new THREE.PlaneGeometry(0.3, 0.3), new THREE.MeshBasicMaterial({
    map: candyRingTexture(), transparent: true, depthWrite: false,
    blending: THREE.AdditiveBlending,               // 바닥 위에 빛이 더해지는 느낌
  }));
  ring.rotation.x = -Math.PI / 2;                   // 바닥에 눕힘
  ring.position.y = 0.005;                          // 바닥보다 살짝 위 (겹쳐 깜빡이지 않게)
  const light = new THREE.PointLight(0xffc857, 0.12, 0.3, 1.5);   // 색, 밝기, 닿는 거리(m), 감쇠
  light.position.y = 0.22;                          // 사탕(0.08m) 위에서 비춤
  g.add(ring, light);
  return g;
}