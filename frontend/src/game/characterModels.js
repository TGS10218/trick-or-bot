import * as THREE from 'three';

// Existing plush characters, created with scene-owned materials/textures.
// These values only style the light; detection and capture remain server-owned.
const FLASH_COLOR = 0xffd27a;
const FLASH_ANGLE = 60;
const FLASH_POWER = 10;
const FLASH_RANGE = 6;

export function createCharacterModels() {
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
  color, roughness: 1, map: FIBER, bumpMap: FIBER, bumpScale: 0.008,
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

return { pumpkin: createPumpkinModel(), boo: createBooModel() };
}
