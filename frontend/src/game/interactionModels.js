import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';

// Local art assets only. These interfaces are not fields in the session API.
// No placement, collision, detection, item effect, or game clock lives here.
// A future adapter must supply real configuration/state before using them in a map.
const PALETTES = {
  1: { roof: 0xd77b32, wall: 0xd9aa71, trim: 0x794b35, accent: 0xa47fc4 },
  2: { roof: 0x7965b9, wall: 0xc0aecf, trim: 0x76668b, accent: 0xc8b5df },
  3: { roof: 0x4e9697, wall: 0xd9d6b7, trim: 0x426e70, accent: 0xc49c54 },
  4: { roof: 0xa94368, wall: 0xe2cfa2, trim: 0x69764c, accent: 0xe9d9b0 },
  5: { roof: 0x39466f, wall: 0xded2b5, trim: 0x53577d, accent: 0xe5bd71 },
};

function kit() {
  const geometries = {
    sphere: new THREE.SphereGeometry(1, 20, 12),
    cylinder: new THREE.CylinderGeometry(1, 1, 1, 20),
    box: new RoundedBoxGeometry(1, 1, 1, 3, 0.13),
  };
  // Tiny deterministic bump texture suggests felt without strands or alpha layers.
  const pixels = new Uint8Array(32 * 32 * 4);
  for (let i = 0; i < 32 * 32; i++) {
    const n = 165 + ((i * 29 + Math.floor(i / 32) * 37) % 70);
    pixels.set([n, n, n, 255], i * 4);
  }
  const felt = new THREE.DataTexture(pixels, 32, 32);
  felt.wrapS = felt.wrapT = THREE.RepeatWrapping;
  felt.repeat.set(3, 3);
  felt.needsUpdate = true;
  const materials = new Map();
  const material = (color, extra = {}) => {
    const key = JSON.stringify([color, extra]);
    if (!materials.has(key)) materials.set(key, new THREE.MeshStandardMaterial({
      color, roughness: 0.95, bumpMap: felt, bumpScale: 0.009, ...extra,
    }));
    return materials.get(key);
  };
  const mesh = (parent, geometry, mat, position, scale = [1, 1, 1]) => {
    const node = new THREE.Mesh(geometry, mat);
    node.position.set(...position);
    node.scale.set(...scale);
    node.castShadow = node.receiveShadow = true;
    parent.add(node);
    return node;
  };
  const ball = (parent, mat, position, scale) => mesh(parent, geometries.sphere, mat, position, scale);
  const box = (parent, mat, position, scale) => mesh(parent, geometries.box, mat, position, scale);
  const cylinder = (parent, mat, position, radius, height) => mesh(parent, geometries.cylinder, mat, position, [radius, height, radius]);
  return { mesh, ball, box, cylinder, material };
}

function starGeometry(radius = 0.1) {
  const shape = new THREE.Shape();
  for (let i = 0; i < 10; i++) {
    const a = Math.PI / 2 + i * Math.PI / 5;
    const r = radius * (i % 2 ? 0.45 : 1);
    const x = Math.cos(a) * r, y = Math.sin(a) * r;
    if (i === 0) shape.moveTo(x, y); else shape.lineTo(x, y);
  }
  shape.closePath();
  return new THREE.ExtrudeGeometry(shape, { depth: 0.025, bevelEnabled: true, bevelSize: 0.012, bevelThickness: 0.012, bevelSegments: 2, steps: 1 });
}

function ring(parent, color, radius, width, y, opacity = 1) {
  const mesh = new THREE.Mesh(new THREE.RingGeometry(radius - width, radius, 48),
    new THREE.MeshBasicMaterial({ color, transparent: opacity < 1, opacity, side: THREE.DoubleSide, depthWrite: false }));
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.y = y;
  parent.add(mesh);
  return mesh;
}

function face(k, group, y, z, size = 1, sleepy = false) {
  const dark = k.material(0x302e40), blush = k.material(0xd88e9e);
  for (const side of [-1, 1]) {
    if (sleepy) {
      const eyelid = k.box(group, dark, [side * 0.115 * size, y, z], [0.1 * size, 0.021 * size, 0.025 * size]);
      eyelid.rotation.z = side * 0.25;
    } else k.ball(group, dark, [side * 0.115 * size, y, z], [0.033 * size, 0.05 * size, 0.022 * size]);
    k.ball(group, blush, [side * 0.19 * size, y - 0.068 * size, z - 0.012], [0.043 * size, 0.022 * size, 0.017]);
  }
  k.ball(group, dark, [0, y - 0.085 * size, z + 0.008], [0.023 * size, 0.016 * size, 0.017 * size]);
}

/** Origin = pad center; house geometry is offset behind it, never the zone itself. */
export function createTreatHouseModel({ themeLevel = 1 } = {}) {
  const p = PALETTES[themeLevel] ?? PALETTES[1], k = kit();
  const group = new THREE.Group();
  group.name = 'treat-house-art';
  const pad = new THREE.Group();
  pad.name = 'pad-center-local-origin';
  group.add(pad);
  const padFill = new THREE.Mesh(new THREE.CircleGeometry(0.38, 48),
    new THREE.MeshBasicMaterial({ color: 0x2773ff, transparent: true, opacity: 0.28, depthWrite: false, side: THREE.DoubleSide }));
  padFill.rotation.x = -Math.PI / 2;
  padFill.position.y = 0.018;
  pad.add(padFill);
  ring(pad, 0x75caff, 0.38, 0.025, 0.024);
  const glow = k.material(0x9bddff, { emissive: 0x408bff, emissiveIntensity: 2 });
  for (const x of [-0.11, 0.11]) k.ball(pad, glow, [x, 0.029, 0.03], [0.065, 0.008, 0.09]);

  const house = new THREE.Group();
  house.name = 'decorative-house-offset';
  house.position.z = -0.97;
  group.add(house);
  const wall = k.material(p.wall), roof = k.material(p.roof), trim = k.material(p.trim), ivory = k.material(0xf5e7c6);
  k.box(house, wall, [0, 0.45, 0], [1.0, 0.86, 0.78]);
  // Soft stone corners and stitched wall seams remain readable at game scale.
  for (const x of [-0.45, 0.45]) for (let i = 0; i < 4; i++) {
    k.box(house, ivory, [x, 0.14 + i * 0.2, 0.32], [0.16, 0.17, 0.19]);
  }
  k.box(house, trim, [0.1, 0.35, 0.406], [0.34, 0.65, 0.065]);
  k.ball(house, trim, [0.1, 0.65, 0.406], [0.17, 0.15, 0.04]);
  for (let x = -0.005; x < 0.23; x += 0.07) k.box(house, k.material(0x533d3c), [x, 0.37, 0.445], [0.012, 0.45, 0.012]);
  k.ball(house, k.material(0xe4b761), [0.2, 0.38, 0.47], [0.024, 0.024, 0.018]);

  const windowMaterial = k.material(0x413c55, { emissive: 0xffbd5a, emissiveIntensity: 0 });
  const window = k.ball(house, windowMaterial, [-0.3, 0.55, 0.42], [0.095, 0.13, 0.025]);
  window.name = 'completion-window';
  for (const dim of [[0.014, 0.26, 0.025], [0.18, 0.014, 0.025]]) k.box(house, trim, [-0.3, 0.55, 0.45], dim);

  if (themeLevel === 4) {
    k.ball(house, roof, [0, 0.91, 0], [0.65, 0.27, 0.55]);
    for (const [x, z] of [[-0.35, 0.2], [0.28, 0.24], [0.05, -0.25], [-0.3, -0.19]]) {
      k.ball(house, ivory, [x, 1.12 - Math.abs(x) * 0.12, z], [0.105, 0.035, 0.085]);
    }
  } else {
    for (let row = 0; row < 4; row++) for (let col = 0; col < 6; col++) {
      const x = (col - 2.5) * 0.205, z = (row - 1.5) * 0.23;
      const tile = k.ball(house, roof, [x, 0.95 + (1 - Math.abs(z) / 0.46) * 0.18, z], [0.14, 0.105, 0.17]);
      tile.rotation.x = -Math.sign(z) * 0.18;
    }
  }
  if (themeLevel === 3) {
    const clock = k.cylinder(house, k.material(p.accent), [0, 1.00, 0.48], 0.13, 0.035);
    clock.rotation.x = Math.PI / 2;
    const dial = k.cylinder(house, ivory, [0, 1.00, 0.505], 0.105, 0.02);
    dial.rotation.x = Math.PI / 2;
    k.box(house, trim, [0, 1.035, 0.52], [0.012, 0.07, 0.012]);
    const hand = k.box(house, trim, [0.035, 1.005, 0.52], [0.075, 0.012, 0.012]);
    hand.rotation.z = 0.45;
  } else if (themeLevel === 5) {
    const gold = k.material(p.accent), star = starGeometry(0.11);
    for (const x of [-0.32, 0.29]) k.mesh(house, star, gold, [x, 1.035, 0.47]);
  } else if (themeLevel === 2) {
    k.ball(house, ivory, [0, 1.01, 0.42], [0.15, 0.15, 0.06]);
    face(k, house, 1.025, 0.48, 0.58, true);
  } else if (themeLevel === 1) {
    const pumpkin = new THREE.Group(); pumpkin.position.set(0, 1.01, 0.47); house.add(pumpkin);
    for (let i = 0; i < 6; i++) {
      const a = i / 6 * Math.PI * 2;
      k.ball(pumpkin, k.material(0xf39735), [Math.cos(a) * 0.08, 0, Math.sin(a) * 0.06], [0.065, 0.12, 0.05]);
    }
    k.box(pumpkin, trim, [0, 0.135, 0], [0.038, 0.075, 0.038]);
  }

  // Exactly three roof lamps, each with an independent material/state.
  const lamps = [];
  for (let i = 0; i < 3; i++) {
    const x = (i - 1) * 0.26;
    k.cylinder(house, trim, [x, 1.22, -0.09], 0.072, 0.09);
    const material = new THREE.MeshStandardMaterial({ color: 0x293247, roughness: 0.3, emissive: 0xffb947, emissiveIntensity: 0 });
    const lamp = k.ball(house, material, [x, 1.31, -0.09], [0.083, 0.083, 0.083]);
    lamp.name = `roof-lamp-${i + 1}`;
    lamps.push(lamp);
  }
  // Low rails flank the house; none cross the pad's center/front approach.
  for (const side of [-1, 1]) {
    for (const z of [-0.35, 0.05]) k.box(group, ivory, [side * 0.55, 0.13, z], [0.055, 0.26, 0.065]);
    k.box(group, trim, [side * 0.55, 0.14, -0.15], [0.045, 0.065, 0.46]);
  }
  const setVisualState = ({ stage = 0, enabled = true } = {}) => {
    const steps = enabled ? Math.max(0, Math.min(3, Math.trunc(stage) || 0)) : 0;
    for (let i = 0; i < lamps.length; i++) {
      lamps[i].material.color.setHex(i < steps ? 0xffd677 : 0x293247);
      lamps[i].material.emissiveIntensity = i < steps ? 1.8 : 0;
    }
    window.material.color.setHex(steps === 3 ? 0xffd182 : 0x413c55);
    window.material.emissiveIntensity = steps === 3 ? 1.4 : 0;
    pad.visible = enabled;
    group.userData.visualStage = steps;
  };
  setVisualState();
  return { group, pad, house, lamps, window, setVisualState };
}

/** Fan dimensions must be explicit: gallery units do not describe a real zone. */
export function createWatcherModel({ themeLevel = 1, fanRadius, fanAngleRad } = {}) {
  if (!(Number.isFinite(fanRadius) && fanRadius > 0 && Number.isFinite(fanAngleRad) && fanAngleRad > 0 && fanAngleRad <= Math.PI * 2)) {
    throw new TypeError('Watcher art needs an explicit fanRadius and fanAngleRad.');
  }
  const p = PALETTES[themeLevel] ?? PALETTES[1], k = kit(), group = new THREE.Group();
  group.name = 'watcher-art';
  const ivory = k.material(0xf1e5d3), roof = k.material(p.roof), dark = k.material(0x272839), gold = k.material(0xc8a060);
  k.cylinder(group, k.material(p.trim), [0, 0.25, 0], 0.22, 0.48);
  for (const y of [0.06, 0.45]) k.cylinder(group, ivory, [0, y, 0], 0.28, 0.1);
  k.ball(group, themeLevel === 1 ? k.material(0xe18c42) : ivory, [0, 0.72, 0], [0.26, 0.26, 0.22]);
  face(k, group, 0.79, 0.196, 1);
  for (const side of [-1, 1]) {
    k.ball(group, ivory, [side * 0.23, 0.58, 0.08], [0.1, 0.07, 0.07]);
    const barrel = k.cylinder(group, gold, [side * 0.09, 0.61, 0.31], 0.075, 0.17);
    barrel.rotation.x = Math.PI / 2;
    const lens = k.cylinder(group, dark, [side * 0.09, 0.61, 0.407], 0.056, 0.02);
    lens.rotation.x = Math.PI / 2;
  }
  if (themeLevel === 3) {
    for (const side of [-1, 1]) for (let i = 0; i < 3; i++) {
      const leg = k.box(group, ivory, [side * (0.25 + i * 0.035), 0.55, -0.13 + i * 0.1], [0.22, 0.06, 0.06]);
      leg.rotation.z = side * 0.6;
    }
  } else if (themeLevel === 2) {
    for (const side of [-1, 1]) {
      const ear = k.mesh(group, new THREE.ConeGeometry(0.075, 0.17, 12), roof, [side * 0.18, 0.95, 0]);
      ear.rotation.z = -side * 0.3;
    }
  } else {
    k.cylinder(group, roof, [0, 0.94, 0], 0.29, 0.045);
    const hat = k.mesh(group, new THREE.ConeGeometry(0.19, 0.35, 16), roof, [0.035, 1.08, 0]);
    hat.rotation.z = -0.15;
    k.mesh(group, starGeometry(0.055), gold, [0.035, 1.075, 0.15]);
  }

  const vertices = [0, 0.012, 0];
  const indices = [], count = 40;
  for (let i = 0; i <= count; i++) {
    const a = -fanAngleRad / 2 + i / count * fanAngleRad;
    vertices.push(Math.sin(a) * fanRadius, 0.012, Math.cos(a) * fanRadius);
    if (i > 0) indices.push(0, i, i + 1);
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3));
  geometry.setIndex(indices);
  const fan = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ color: 0xc69358, transparent: true, opacity: 0.12, side: THREE.DoubleSide, depthWrite: false }));
  fan.name = 'visual-fan-only';
  group.add(fan);
  const borderPoints = [new THREE.Vector3(0, 0.021, 0)];
  for (let i = 0; i <= count; i++) {
    const a = -fanAngleRad / 2 + i / count * fanAngleRad;
    borderPoints.push(new THREE.Vector3(Math.sin(a) * fanRadius, 0.021, Math.cos(a) * fanRadius));
  }
  borderPoints.push(borderPoints[0].clone());
  const border = new THREE.Line(new THREE.BufferGeometry().setFromPoints(borderPoints), new THREE.LineDashedMaterial({ color: 0xdcb271, dashSize: 0.07, gapSize: 0.035, transparent: true, opacity: 0.8 }));
  border.computeLineDistances(); group.add(border);
  const setVisualState = ({ detected = false, visible = true } = {}) => {
    group.visible = visible;
    fan.material.color.setHex(detected ? 0xff604c : 0xc69358);
    fan.material.opacity = detected ? 0.25 : 0.10;
    border.material.color.setHex(detected ? 0xff755c : 0xdcb271);
  };
  setVisualState();
  return { group, fan, setVisualState };
}

export function createHourglassModel() {
  const k = kit(), group = new THREE.Group(); group.name = 'hourglass-art';
  const purple = k.material(0x9b7ad0), ivory = k.material(0xffe4ae), gold = k.material(0xffd166, { emissive: 0xea9b30, emissiveIntensity: 0.4 });
  for (const y of [0.13, 0.82]) {
    k.cylinder(group, purple, [0, y, 0], 0.23, 0.12);
    k.cylinder(group, ivory, [0, y + 0.055, 0], 0.235, 0.021);
  }
  for (const x of [-0.185, 0.185]) for (const z of [-0.12, 0.12]) {
    k.cylinder(group, ivory, [x, 0.47, z], 0.024, 0.60);
    for (const y of [0.22, 0.73]) k.ball(group, gold, [x, y, z], [0.04, 0.04, 0.04]);
  }
  const points = [[0.16, 0.23], [0.17, 0.29], [0.13, 0.36], [0.025, 0.47], [0.13, 0.58], [0.17, 0.65], [0.16, 0.72]].map(([x, y]) => new THREE.Vector2(x, y));
  const glass = new THREE.MeshPhysicalMaterial({ color: 0xd1ebff, transparent: true, opacity: 0.25, roughness: 0.08, side: THREE.DoubleSide, depthWrite: false });
  k.mesh(group, new THREE.LatheGeometry(points, 28), glass, [0, 0, 0]);
  const topSand = k.mesh(group, new THREE.ConeGeometry(0.135, 0.15, 24), gold, [0, 0.58, 0]); topSand.rotation.z = Math.PI;
  k.mesh(group, new THREE.ConeGeometry(0.135, 0.1, 24), gold, [0, 0.27, 0]);
  k.cylinder(group, gold, [0, 0.41, 0], 0.009, 0.20);
  const crossV = k.box(group, gold, [0, 0.13, 0.231], [0.035, 0.09, 0.025]);
  k.box(group, gold, [0, 0.13, 0.231], [0.09, 0.035, 0.025]); crossV.name = 'time-item-symbol';
  const star = k.mesh(group, starGeometry(0.065), gold, [0, 0.89, 0]); star.rotation.x = -Math.PI / 2;
  ring(group, 0xffd981, 0.28, 0.012, 0.02, 0.7);
  return { group, setVisualState: ({ visible = true } = {}) => { group.visible = visible; } };
}

export function createCloakModel() {
  const k = kit(), group = new THREE.Group(); group.name = 'cloak-art';
  const cloth = k.material(0x8baabb, { transparent: true, opacity: 0.82, side: THREE.DoubleSide });
  const lining = k.material(0xe4ead9, { emissive: 0x79b5c2, emissiveIntensity: 0.15 });
  const shape = new THREE.CylinderGeometry(0.12, 0.34, 0.58, 40, 8, true, 0.25, Math.PI * 2 - 0.5);
  const positions = shape.attributes.position;
  for (let i = 0; i < positions.count; i++) {
    const x = positions.getX(i), z = positions.getZ(i), y = positions.getY(i);
    const ripple = 1 + Math.cos(Math.atan2(x, z) * 8) * 0.075;
    positions.setXYZ(i, x * ripple, y, z * ripple);
  }
  shape.computeVertexNormals();
  k.mesh(group, shape, cloth, [0, 0.39, 0]);
  const hood = k.ball(group, cloth, [0, 0.79, -0.015], [0.2, 0.22, 0.19]); hood.rotation.z = -0.10;
  k.ball(group, k.material(0x354b5b), [0, 0.77, 0.15], [0.125, 0.15, 0.032]);
  const trim = new THREE.TorusGeometry(0.145, 0.016, 8, 36);
  k.mesh(group, trim, lining, [0, 0.775, 0.168], [0.92, 1.1, 1]);
  const hem = new THREE.TorusGeometry(0.34, 0.018, 8, 48);
  const hemMesh = k.mesh(group, hem, lining, [0, 0.1, 0]); hemMesh.rotation.x = Math.PI / 2;
  const gold = k.material(0xeac77b), star = starGeometry(0.047);
  for (const [x, y, z] of [[-0.12, 0.38, 0.24], [0.17, 0.25, 0.265], [0.02, 0.54, 0.18]]) k.mesh(group, star, gold, [x, y, z]);
  for (const side of [-1, 1]) k.box(group, lining, [side * 0.045, 0.56, 0.19], [0.012, 0.16, 0.012]);
  ring(group, 0xa6dded, 0.39, 0.014, 0.02, 0.7);
  return { group, setVisualState: ({ visible = true } = {}) => { group.visible = visible; } };
}

/** Dispose unique resources once, including shared geometries/material textures. */
export function disposeArtObject(root) {
  const geometries = new Set(), materials = new Set(), textures = new Set();
  root.traverse(node => {
    if (node.geometry) geometries.add(node.geometry);
    for (const material of (Array.isArray(node.material) ? node.material : [node.material])) {
      if (!material) continue;
      materials.add(material);
      for (const value of Object.values(material)) if (value?.isTexture) textures.add(value);
    }
  });
  for (const texture of textures) texture.dispose();
  for (const geometry of geometries) geometry.dispose();
  for (const material of materials) material.dispose();
}
