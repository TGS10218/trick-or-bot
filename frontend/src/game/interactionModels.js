// 트릿 집·웹캠 파수꾼·모래시계·망토의 절차적 3D 모델. 모양만 그리고 위치·판정은 호출하는 쪽이 정한다.

import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { createMushroomWatchpostHouse } from './mushroomWatchpost.js';
import { createMushroomWatchpostCat } from './mushroomWatchpostCat.js';
import { createBlanketWatchpostHouse } from './blanketWatchpost.js';

// Art only: the caller supplies authoritative zone dimensions and visual state.
// Model offsets never become game positions, collision geometry or detection tests.
// Defaults are gallery specimen dimensions, not placement or gameplay rules.
const PALETTES = {
  1: { roof: 0xd77b32, wall: 0xd9aa71, trim: 0x794b35, accent: 0xa47fc4 },
  2: { roof: 0x7965b9, wall: 0xc0aecf, trim: 0x76668b, accent: 0xc8b5df },
  3: { roof: 0x4e9697, wall: 0xd9d6b7, trim: 0x426e70, accent: 0xc49c54 },
  4: { roof: 0xa94368, wall: 0xe2cfa2, trim: 0x69764c, accent: 0xe9d9b0 },
  5: { roof: 0x39466f, wall: 0xded2b5, trim: 0x53577d, accent: 0xe5bd71 },
};

function kit({ plush = false } = {}) {
  const geometries = {
    sphere: new THREE.SphereGeometry(1, plush ? 32 : 20, plush ? 20 : 12),
    cylinder: new THREE.CylinderGeometry(1, 1, 1, plush ? 32 : 20),
    box: new RoundedBoxGeometry(1, 1, 1, 3, 0.13),
  };
  // Tiny deterministic bump texture suggests felt without strands or alpha layers.
  const size = plush ? 128 : 32;
  const pixels = new Uint8Array(size * size * 4);
  const fibers = plush ? new Uint8Array(size * size * 4) : null;
  for (let i = 0; i < size * size; i++) {
    const x = i % size, y = Math.floor(i / size);
    // Fine crossing fibres belong only to the reference cottage/cat materials.
    const n = plush ? Math.round(150 + 23 * Math.sin(x * 1.7 + Math.sin(y * .48) * 3)
      + 18 * Math.cos(y * 2.1 + Math.sin(x * .57) * 2) + ((i * 29 + y * 37) % 29))
      : 165 + ((i * 29 + y * 37) % 70);
    pixels.set([n, n, n, 255], i * 4);
    if (fibers) { const shade = Math.round(239 + (n - 150) * .18); fibers.set([shade, shade, shade, 255], i * 4); }
  }
  const felt = new THREE.DataTexture(pixels, size, size);
  felt.wrapS = felt.wrapT = THREE.RepeatWrapping;
  felt.repeat.set(3, 3);
  felt.needsUpdate = true;
  const fiberMap = fibers ? new THREE.DataTexture(fibers, size, size) : null;
  if (fiberMap) {
    fiberMap.wrapS = fiberMap.wrapT = THREE.RepeatWrapping; fiberMap.repeat.set(3, 3);
    fiberMap.colorSpace = THREE.SRGBColorSpace; fiberMap.needsUpdate = true;
    for (const texture of [felt, fiberMap]) {
      texture.magFilter = THREE.LinearFilter; texture.minFilter = THREE.LinearMipmapLinearFilter;
      texture.generateMipmaps = true;
    }
  }
  const materials = new Map();
  const material = (color, extra = {}) => {
    const key = JSON.stringify([color, extra]);
    if (!materials.has(key)) materials.set(key, new THREE.MeshStandardMaterial({
      color, roughness: 0.95, bumpMap: felt, bumpScale: plush ? 0.014 : 0.009,
      ...(plush ? { map: fiberMap } : {}), ...extra,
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

function moonGeometry(radius = .11) {
  const shape = new THREE.Shape();
  shape.absarc(0, 0, radius, Math.PI * .28, Math.PI * 1.72, false);
  shape.quadraticCurveTo(radius * .24, -radius * .44, radius * .22, 0);
  shape.quadraticCurveTo(radius * .24, radius * .44,
    Math.cos(Math.PI * .28) * radius, Math.sin(Math.PI * .28) * radius);
  shape.closePath();
  return new THREE.ExtrudeGeometry(shape, { depth: .016, bevelEnabled: true,
    bevelSize: .006, bevelThickness: .006, bevelSegments: 2, steps: 1 });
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

function softThread(k, parent, material, points, radius = 0.006) {
  const curve = new THREE.CatmullRomCurve3(points.map(point => new THREE.Vector3(...point)));
  return k.mesh(parent, new THREE.TubeGeometry(curve, Math.max(8, points.length * 5), radius, 5, false), material, [0, 0, 0]);
}

function workshopGear(k, parent, material, position, radius) {
  const gear = new THREE.Group(); gear.position.set(...position); parent.add(gear);
  k.mesh(gear, new THREE.TorusGeometry(radius * 0.62, radius * 0.19, 6, 20), material, [0, 0, 0]);
  for (let i = 0; i < 10; i++) {
    const a = i * Math.PI / 5;
    const tooth = k.box(gear, material, [Math.sin(a) * radius * 0.83, Math.cos(a) * radius * 0.83, 0],
      [radius * 0.32, radius * 0.36, radius * 0.32]);
    tooth.rotation.z = -a;
  }
  return gear;
}

/**
 * Origin = authoritative pad center. Only the building/fence use art offsets.
 * appearance coordinates are local Three.js X/Z; +X east, +Z map south.
 * The default house placement is for the standalone specimen gallery only.
 */
export function createTreatHouseModel({ themeLevel = 1, padRadius = 0.38, appearance = {} } = {}) {
  if (!(Number.isFinite(padRadius) && padRadius > 0)) throw new TypeError('Treat pad needs a positive radius.');
  const {
    houseOffset = [0, -0.97], houseYawRad = 0, houseScale = 1, fence = null,
    progressLights = 'roof-lamps',
  } = appearance;
  const referenceCottage = themeLevel === 4 && appearance.houseStyle === 'mushroom-watchpost';
  const referenceFortress = themeLevel === 5 && appearance.houseStyle === 'blanket-watchpost';
  const referenceHouse = referenceCottage || referenceFortress;
  const integratedLights = referenceHouse || progressLights === 'window-door-lantern';
  if (!(Array.isArray(houseOffset) && houseOffset.length === 2 && houseOffset.every(Number.isFinite)
    && Number.isFinite(houseYawRad) && Number.isFinite(houseScale) && houseScale > 0)) {
    throw new TypeError('Treat house appearance needs a finite offset, yaw and positive scale.');
  }
  const p = PALETTES[themeLevel] ?? PALETTES[1], k = kit({ plush: referenceHouse });
  // A more detailed house skin must not change the existing level 5 pad art.
  const padKit = referenceFortress ? kit() : k;
  const group = new THREE.Group();
  group.name = 'treat-house-art';
  const pad = new THREE.Group();
  pad.name = 'pad-center-local-origin';
  group.add(pad);
  const padFill = new THREE.Mesh(new THREE.CircleGeometry(padRadius, 64),
    new THREE.MeshBasicMaterial({ color: 0x2773ff, transparent: true, opacity: 0.28, depthWrite: false, side: THREE.DoubleSide }));
  padFill.rotation.x = -Math.PI / 2;
  padFill.position.y = 0.018;
  pad.add(padFill);
  padFill.name = 'authoritative-treat-pad';
  const padRim = ring(pad, 0x75caff, padRadius, Math.min(0.025, padRadius * 0.08), 0.024);
  const padInnerRim = ring(pad, 0x4a94ff, padRadius * 0.91, padRadius * 0.018, 0.025, 0.55);
  const glow = padKit.material(0x9bddff, { emissive: 0x408bff, emissiveIntensity: 2 });
  for (const angle of [0, Math.PI * 2 / 3, Math.PI * 4 / 3]) {
    padKit.ball(pad, glow, [Math.sin(angle) * padRadius * 0.69, 0.029, Math.cos(angle) * padRadius * 0.69],
      [padRadius * 0.065, 0.005, padRadius * 0.065]);
  }

  // Display-only light, rooted at the authoritative pad (never the house offset).
  // Allocate once; low-opacity shells, rings and fine rays leave Pumpkin readable.
  const risingLight = new THREE.Group();
  risingLight.name = 'treat-pad-rising-light'; risingLight.visible = false;
  pad.add(risingLight);
  const lightHeight = padRadius * 1.4;
  const lightMaterial = (opacity) => new THREE.MeshBasicMaterial({ color: 0x75ffaa,
    transparent: true, opacity, depthWrite: false, side: THREE.DoubleSide,
    blending: THREE.AdditiveBlending, toneMapped: false });
  const shell = new THREE.Mesh(new THREE.CylinderGeometry(padRadius * .91, padRadius * .91,
    lightHeight, 32, 1, true), lightMaterial(.035));
  shell.position.y = .03 + lightHeight / 2; risingLight.add(shell);
  const risingRings = [];
  const bandGeometry = new THREE.RingGeometry(padRadius * .86, padRadius * .90, 48);
  for (let i = 0; i < 3; i++) {
    const band = new THREE.Mesh(bandGeometry, lightMaterial(0));
    band.rotation.x = -Math.PI / 2; risingLight.add(band); risingRings.push(band);
  }
  const risingRays = [];
  const rayGeometry = new THREE.PlaneGeometry(padRadius * .025, lightHeight * .28);
  for (let i = 0; i < 6; i++) {
    const a = i * Math.PI / 3;
    const ray = new THREE.Mesh(rayGeometry, lightMaterial(0));
    ray.position.set(Math.sin(a) * padRadius * .75, 0, Math.cos(a) * padRadius * .75);
    ray.rotation.y = a; risingLight.add(ray); risingRays.push(ray);
  }
  let padLightTime = 0, padActive = false;
  const updatePadLight = () => {
    const phase = padLightTime / 2.4;
    for (let i = 0; i < risingRings.length; i++) {
      const t = (phase + i / risingRings.length) % 1, band = risingRings[i];
      band.position.y = .035 + t * lightHeight;
      band.scale.setScalar(.90 + .10 * t);
      band.material.opacity = Math.sin(t * Math.PI) * .18;
    }
    for (let i = 0; i < risingRays.length; i++) {
      const t = (phase + i / risingRays.length) % 1, ray = risingRays[i];
      ray.position.y = .035 + lightHeight * (.14 + t * .72);
      ray.material.opacity = Math.sin(t * Math.PI) * .24;
    }
  };
  updatePadLight();

  const house = new THREE.Group();
  house.name = 'decorative-house-offset';
  house.position.set(houseOffset[0], 0, houseOffset[1]);
  house.rotation.y = houseYawRad;
  house.scale.setScalar(houseScale);
  group.add(house);
  const wall = k.material(p.wall), roof = k.material(p.roof), trim = k.material(p.trim), ivory = k.material(0xf5e7c6);
  let door, window, roofPerch = null, progressGlows = [];
  const lamps = [];
  if (referenceHouse) {
    const artwork = referenceFortress ? createBlanketWatchpostHouse({ k, house })
      : createMushroomWatchpostHouse({ k, house });
    ({ door, window, roofPerch, progressGlows = [] } = artwork); lamps.push(...artwork.lamps);
  } else {
    if (themeLevel === 4) {
      const stem = k.cylinder(house, wall, [0, 0.45, 0], .48, .86);
      stem.scale.z *= .82; stem.name = 'mushroom-house-soft-stem';
    } else k.box(house, wall, [0, 0.45, 0], [1.0, 0.86, 0.78]);
    if (themeLevel === 5) {
      const cushions = new THREE.Group(); cushions.name = 'fortress-cream-cushion-walls'; house.add(cushions);
      for (let row = 0; row < 3; row++) {
        const y = .17 + row * .255;
        for (const side of [-1, 1]) for (let col = 0; col < 3; col++) {
          k.box(cushions, row % 2 ? wall : ivory,
            [side * .47, y, -.26 + col * .26], [.12, .235, .245]);
          k.box(cushions, trim, [side * .534, y - .07, -.26 + col * .26], [.006, .01, .15]);
        }
        for (let col = 0; col < 4; col++) k.box(cushions, row % 2 ? ivory : wall,
          [-.36 + col * .24, y, -.38], [.23, .235, .095]);
      }
    }
    if (themeLevel === 2) {
      const stone = k.material(0xb6a2c9), paleStone = k.material(0xc9b9d6);
      for (let row = 0; row < 4; row++) {
        const y = 0.14 + row * 0.19;
        for (const side of [-1, 1]) for (let col = 0; col < 3; col++) {
          k.box(house, (row + col) % 3 === 0 ? paleStone : stone,
            [side * 0.505, y, (col - 1) * 0.235], [0.03, 0.17, 0.21]);
        }
        for (let col = 0; col < 4; col++) {
          k.box(house, (row + col) % 3 === 0 ? paleStone : stone,
            [(col - 1.5) * 0.23, y, -0.398], [0.21, 0.17, 0.025]);
        }
      }
    }
    // Soft stone corners and stitched wall seams remain readable at game scale.
    for (const x of [-0.45, 0.45]) for (let i = 0; i < 4; i++) {
      k.box(house, ivory, [x, 0.14 + i * 0.2, 0.32], [0.16, 0.17, 0.19]);
    }
    door = k.box(house, trim, [0.1, 0.35, 0.406], [0.34, 0.65, 0.065]);
    door.name = 'treat-door-facing-local-positive-z';
    k.ball(house, trim, [0.1, 0.65, 0.406], [0.17, 0.15, 0.04]);
    for (let x = -0.005; x < 0.23; x += 0.07) k.box(house, k.material(0x533d3c), [x, 0.37, 0.445], [0.012, 0.45, 0.012]);
    k.ball(house, k.material(0xe4b761), [0.2, 0.38, 0.47], [0.024, 0.024, 0.018]);

    const windowMaterial = k.material(0x413c55, { emissive: 0xffbd5a, emissiveIntensity: 0 });
    window = k.ball(house, windowMaterial, [-0.3, 0.55, 0.42], [0.095, 0.13, 0.025]);
    window.name = integratedLights ? 'progress-window-light' : 'completion-window';
    for (const dim of [[0.014, 0.26, 0.025], [0.18, 0.014, 0.025]]) k.box(house, trim, [-0.3, 0.55, 0.45], dim);

    if (themeLevel === 4) {
      const cap = k.ball(house, roof, [0, 0.91, 0], [0.65, 0.27, 0.53]);
      cap.name = 'mushroom-house-berry-cap';
      k.ball(house, ivory, [0, .86, 0], [.63, .055, .51]);
      for (const [x, z] of [[-0.35, 0.2], [0.28, 0.24], [0.05, -0.25], [-0.3, -0.19]]) {
        k.ball(house, ivory, [x, 1.12 - Math.abs(x) * 0.12, z], [0.105, 0.035, 0.085]);
      }
      const root = k.material(0x9d895e), leaf = k.material(0x7c8d51);
      for (const side of [-1, 1]) {
        softThread(k, house, root, [[side * .43, .74, -.2], [side * .48, .39, -.13],
          [side * .48, .12, -.19], [side * .55, .06, -.25]], .032);
        for (let i = 0; i < 3; i++) {
          const sprig = k.ball(house, leaf, [side * .47, .19 + i * .105, -.20], [.065, .025, .033]);
          sprig.rotation.z = side * (.4 + i * .15);
        }
      }
    } else if (themeLevel === 5) {
      // The blanket skin is authored to the mushroom roof's local envelope:
      // X ±.65, Z ±.53, top 1.18. It does not rescale the house, pad or threshold.
      const quilt = new THREE.Group(); quilt.name = 'fortress-low-quilt-roof'; house.add(quilt);
      k.ball(quilt, roof, [0, .94, 0], [.65, .24, .53]);
      const edge = k.material(0x707b9d), seam = k.material(0x929bb4);
      k.ball(quilt, edge, [0, .866, 0], [.632, .037, .515]);
      for (let row = 0; row < 3; row++) for (let col = 0; col < 5; col++) {
        const x = (col - 2) * .222, z = (row - 1) * .264;
        const rise = Math.sqrt(Math.max(0, 1 - (x / .65) ** 2 - (z / .53) ** 2));
        const cushion = k.ball(quilt, (col + row) % 4 === 0 ? k.material(0x44537d) : roof,
          [x, .925 + rise * .16, z], [.137, .083, .162]);
        cushion.rotation.z = -x * .18;
        for (let stitch = 0; stitch < 3; stitch++) k.box(quilt, seam,
          [x - .075 + stitch * .075, .974 + rise * .16, z + .092], [.027, .008, .012]);
      }
    } else {
      for (let row = 0; row < 4; row++) for (let col = 0; col < 6; col++) {
        const x = (col - 2.5) * 0.205, z = (row - 1.5) * 0.23;
        const tile = k.ball(house, roof, [x, 0.95 + (1 - Math.abs(z) / 0.46) * 0.18, z], [0.14, 0.105, 0.17]);
        tile.rotation.x = -Math.sign(z) * 0.18;
      }
    }
    if (themeLevel === 3) {
      const brass = k.material(p.accent);
      const clock = k.cylinder(house, brass, [0, 1.00, 0.48], 0.13, 0.035);
      clock.name = 'workshop-roof-clock';
      clock.rotation.x = Math.PI / 2;
      const dial = k.cylinder(house, ivory, [0, 1.00, 0.505], 0.105, 0.02);
      dial.rotation.x = Math.PI / 2;
      k.box(house, trim, [0, 1.035, 0.52], [0.012, 0.07, 0.012]);
      const hand = k.box(house, trim, [0.035, 1.005, 0.52], [0.075, 0.012, 0.012]);
      hand.rotation.z = 0.45;
      for (let i = 0; i < 12; i++) {
        const a = i * Math.PI / 6;
        k.ball(house, trim, [Math.sin(a) * 0.084, 1 + Math.cos(a) * 0.084, 0.521], [0.006, 0.006, 0.004]);
      }
      for (const [x, y, radius] of [[-0.32, 0.18, 0.082], [0.37, 0.21, 0.067], [0.36, 0.72, 0.065]]) {
        const gear = workshopGear(k, house, brass, [x, y, 0.424], radius);
        gear.name = 'workshop-brass-gear';
      }
      // Fine yarn webs sit against the side walls, clear of the door and window.
      const web = new THREE.Group(); web.name = 'workshop-soft-thread-web'; house.add(web);
      for (const side of [-1, 1]) {
        const x = side * 0.516;
        const anchor = [x, 0.85, -0.30];
        for (const endpoint of [[x, 0.46, -0.30], [x, 0.52, -0.08], [x, 0.68, 0.16], [x, 0.85, 0.22]]) {
          softThread(k, web, ivory, [anchor, endpoint], 0.005);
        }
        for (const amount of [0.38, 0.70, 1]) {
          softThread(k, web, ivory, [
            [x, 0.85 - 0.39 * amount, -0.30],
            [x, 0.85 - 0.31 * amount, -0.30 + 0.20 * amount],
            [x, 0.85 - 0.18 * amount, -0.30 + 0.42 * amount],
            [x, 0.85, -0.30 + 0.52 * amount],
          ], 0.004);
        }
      }
    } else if (themeLevel === 5) {
      const gold = k.material(p.accent), star = starGeometry(.078);
      const motifs = new THREE.Group(); motifs.name = 'fortress-star-moon-embroidery'; house.add(motifs);
      k.mesh(motifs, star, gold, [-.32, 1.00, .447]);
      k.mesh(motifs, star, gold, [.35, 1.015, .399]);
      const moon = k.mesh(motifs, moonGeometry(.082), gold, [-.17, 1.109, .23]);
      moon.rotation.x = -.55;
      const ghost = new THREE.Group(); ghost.name = 'fortress-little-ghost-badge'; house.add(ghost);
      k.ball(ghost, ivory, [.09, .953, .49], [.069, .075, .018]);
      for (const side of [-1, 1]) {
        k.ball(ghost, ivory, [.09 + side * .044, .905, .49], [.032, .025, .017]);
        k.ball(ghost, trim, [.09 + side * .024, .96, .51], [.007, .012, .006]);
      }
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

    // The rooftop watchpost uses the house itself for its three progress lights.
    // All other houses retain the original three roof lamps and completion window.
    if (integratedLights) {
      const lightMaterial = () => new THREE.MeshStandardMaterial({
        color: 0x293247, roughness: 0.4, emissive: 0xffbd5a, emissiveIntensity: 0,
      });
      const doorLight = k.box(house, lightMaterial(), [.1, .54, .469], [.19, .22, .026]);
      doorLight.name = 'progress-door-light';
      k.box(house, ivory, [.1, .54, .488], [.015, .23, .012]);
      k.box(house, ivory, [.1, .54, .488], [.20, .015, .012]);

      // A single low lantern leaves the central roof clear for the cat's silhouette.
      const brass = k.material(0xb99558);
      k.cylinder(house, brass, [.43, 1.08, .24], .10, .055);
      const lantern = k.ball(house, lightMaterial(), [.43, 1.19, .24], [.082, .105, .082]);
      lantern.name = 'progress-roof-lantern';
      k.cylinder(house, brass, [.43, 1.295, .24], .10, .032);
      k.ball(house, ivory, [.43, 1.328, .24], [.073, .029, .073]);
      for (const side of [-1, 1]) k.box(house, brass,
        [.43 + side * .075, 1.19, .24], [.012, .20, .014]);
      lamps.push(window, doorLight, lantern);

      // The mounting origin is the top of a felt cushion, not a gameplay anchor.
      const cushion = k.cylinder(house, k.material(0x7b8656), [0, 1.17, -.04], .29, .07);
      cushion.scale.z *= .9;
      cushion.name = 'watchpost-felt-roof-cushion';
      roofPerch = new THREE.Object3D();
      roofPerch.name = 'watchpost-roof-perch';
      roofPerch.position.set(0, 1.205, -.04);
      house.add(roofPerch);
    } else {
      for (let i = 0; i < 3; i++) {
        const x = (i - 1) * 0.26;
        k.cylinder(house, trim, [x, 1.22, -0.09], 0.072, 0.09);
        const material = new THREE.MeshStandardMaterial({ color: 0x293247, roughness: 0.3, emissive: 0xffb947, emissiveIntensity: 0 });
        const lamp = k.ball(house, material, [x, 1.31, -0.09], [0.083, 0.083, 0.083]);
        lamp.name = `roof-lamp-${i + 1}`;
        lamps.push(lamp);
      }
    }
  }
  const fenceGroup = new THREE.Group();
  fenceGroup.name = 'low-south-boundary-fence';
  group.add(fenceGroup);
  if (fence) {
    const { minX, maxX, z, height } = fence;
    if (![minX, maxX, z, height].every(Number.isFinite) || maxX <= minX || height <= 0) {
      throw new TypeError('Treat fence needs finite bounds and a positive height.');
    }
    // One low southern boundary; the northern approach and house-door gap stay open.
    const count = Math.max(2, Math.ceil((maxX - minX) / 0.24));
    for (let i = 0; i <= count; i++) {
      k.box(fenceGroup, ivory, [minX + (maxX - minX) * i / count, height / 2, z],
        [0.045, height, 0.052]);
    }
    k.box(fenceGroup, trim, [(minX + maxX) / 2, height * 0.48, z],
      [maxX - minX, Math.min(0.035, height * 0.3), 0.033]);
  }
  const setVisualState = ({ stage = 0, enabled = true, occupied = false, completed = false } = {}) => {
    const steps = enabled ? (completed ? 3 : Math.max(0, Math.min(3, Math.trunc(stage) || 0))) : 0;
    for (let i = 0; i < lamps.length; i++) {
      lamps[i].material.color.setHex(i < steps ? (referenceHouse ? 0xffcf52 : 0xffd677) : 0x293247);
      lamps[i].material.emissiveIntensity = i < steps ? (referenceHouse ? 1.4 : 1.8) : 0;
      if (progressGlows[i]) progressGlows[i].visible = i < steps;
    }
    if (!integratedLights) {
      window.material.color.setHex(steps === 3 ? 0xffd182 : 0x413c55);
      window.material.emissiveIntensity = steps === 3 ? 1.4 : 0;
    }
    pad.visible = enabled;
    const active = enabled && !completed && occupied;
    if (active !== padActive) { padLightTime = 0; updatePadLight(); }
    padActive = active; risingLight.visible = active;
    padFill.material.color.setHex(completed ? 0x737c85 : active ? 0x35ff79 : 0x2773ff);
    padFill.material.opacity = completed ? .40 : active ? .58 : .28;
    padRim.material.color.setHex(completed ? 0x9aa4a8 : active ? 0xa2ffce : 0x75caff);
    padRim.material.transparent = completed;
    padRim.material.opacity = completed ? .70 : 1;
    padInnerRim.material.color.setHex(completed ? 0x737c85 : active ? 0x56ee93 : 0x4a94ff);
    padInnerRim.material.opacity = completed ? .28 : active ? .75 : .55;
    glow.color.setHex(completed ? 0x9aa4a8 : active ? 0xb6ffd1 : 0x9bddff);
    glow.emissive.setHex(completed ? 0x737c85 : active ? 0x35ff79 : 0x408bff);
    glow.emissiveIntensity = completed ? .08 : 2;
    group.userData.visualStage = steps;
    group.userData.padState = completed ? 'completed' : active ? 'occupied' : 'idle';
  };

  // Caller triggers this only for an authoritative completion transition. This
  // brief visual clock has no effect on zone timing, rewards or game state.
  const celebration = new THREE.Group();
  celebration.name = 'treat-completion-sparkles'; celebration.visible = false;
  house.add(celebration);
  const sparkleMaterial = new THREE.MeshBasicMaterial({ color: 0xffd887, transparent: true, depthWrite: false });
  const sparkles = [];
  for (let i = 0; i < 16; i++) {
    const a = i * Math.PI * 2 / 16;
    const sparkle = k.ball(celebration, sparkleMaterial, [Math.cos(a) * 0.1, 1.38, Math.sin(a) * 0.1], [0.023, 0.023, 0.023]);
    sparkle.castShadow = sparkle.receiveShadow = false;
    sparkles.push(sparkle);
  }
  let celebrationTime = 0;
  const resetCelebration = () => { celebration.visible = false; celebrationTime = 0; };
  const celebrate = () => {
    // Garden/fortress completion uses the once-only fanfare/window/lamps.
    if (appearance.celebration === false || [4, 5].includes(themeLevel)) return;
    celebrationTime = 0; celebration.visible = true; sparkleMaterial.opacity = 1;
    for (const sparkle of sparkles) sparkle.position.set(0, 1.38, 0);
  };
  const update = (deltaSeconds = 0) => {
    const dt = Math.max(0, Number.isFinite(deltaSeconds) ? deltaSeconds : 0);
    if (padActive && dt > 0) {
      padLightTime = (padLightTime + dt) % 2.4;
      updatePadLight();
    }
    if (!celebration.visible) return;
    celebrationTime += dt;
    const progress = Math.min(1, celebrationTime / 1.2);
    for (let i = 0; i < sparkles.length; i++) {
      const a = i * Math.PI * 2 / sparkles.length, reach = progress * (0.34 + (i % 3) * 0.035);
      sparkles[i].position.set(Math.cos(a) * reach,
        1.38 + Math.sin(progress * Math.PI) * (0.28 + (i % 4) * 0.045), Math.sin(a) * reach);
    }
    sparkleMaterial.opacity = 1 - progress;
    if (progress === 1) resetCelebration();
  };
  setVisualState();
  group.updateMatrixWorld(true);
  const bounds = new THREE.Box3().setFromObject(group);
  return { group, pad, padFill, padRim, padInnerRim, risingLight, house, door, fence: fenceGroup, lamps, window, roofPerch, progressGlows, bounds, padRadius,
    celebration, celebrate, resetCelebration, update, setVisualState };
}

/**
 * Origin = surveillance anchor, with local +Z facing the centre of the fan.
 * The caller rotates the complete group through the existing map transform.
 * Scaling the pedestal/figure does not scale authoritative fan dimensions.
 */
export function createWatcherModel({ themeLevel = 1, fanRadius, fanAngleRad, appearance = {} } = {}) {
  if (!(Number.isFinite(fanRadius) && fanRadius > 0 && Number.isFinite(fanAngleRad) && fanAngleRad > 0 && fanAngleRad <= Math.PI * 2)) {
    throw new TypeError('Watcher art needs an explicit fanRadius and fanAngleRad.');
  }
  const { modelScale = 1, pedestal = true } = appearance;
  if (!(Number.isFinite(modelScale) && modelScale > 0)) throw new TypeError('Watcher appearance needs a positive model scale.');
  const blanketCat = themeLevel === 5 && appearance.figureStyle === 'blanket-cat';
  const referenceCat = (themeLevel === 4 && appearance.figureStyle === 'cottage-cat') || blanketCat;
  const p = PALETTES[themeLevel] ?? PALETTES[1], k = kit({ plush: referenceCat }), group = new THREE.Group();
  group.name = 'watcher-art';
  const body = new THREE.Group(); body.name = pedestal ? 'watcher-pedestal-and-figure' : 'watcher-rooftop-figure';
  body.scale.setScalar(modelScale); group.add(body);
  const figure = new THREE.Group();
  figure.name = themeLevel === 2 ? 'binocular-crow' : themeLevel === 3 ? 'binocular-spider'
    : themeLevel === 4 ? 'binocular-fluffy-cat' : themeLevel === 5 ? 'binocular-sleepy-cat' : 'binocular-watcher';
  body.add(figure);
  const ivory = k.material(0xf1e5d3), roof = k.material(p.roof), dark = k.material(0x272839), gold = k.material(0xc8a060);
  if (pedestal && themeLevel === 5) {
    const pedestal = new THREE.Group(); pedestal.name = 'watcher-cushion-pedestal'; body.add(pedestal);
    for (let row = 0; row < 3; row++) {
      k.box(pedestal, row === 1 ? roof : ivory, [0, .085 + row * .17, 0], [.48, .16, .48]);
      for (let stitch = 0; stitch < 4; stitch++) k.box(pedestal, k.material(p.trim),
        [-.15 + stitch * .10, .085 + row * .17, .241], [.04, .008, .007]);
    }
  } else if (pedestal) {
    k.cylinder(body, k.material(p.trim), [0, 0.25, 0], 0.22, 0.48);
    for (const y of [0.06, 0.45]) k.cylinder(body, ivory, [0, y, 0], 0.28, 0.1);
  }
  if (pedestal && themeLevel === 3) {
    const yarn = k.material(0x59968c), winding = new THREE.TorusGeometry(0.219, 0.009, 5, 24);
    const spool = new THREE.Group(); spool.name = 'watcher-teal-thread-spool'; body.add(spool);
    for (let i = 0; i < 14; i++) {
      const thread = k.mesh(spool, winding, yarn, [0, 0.11 + i * 0.023, 0]);
      thread.rotation.x = Math.PI / 2 + (i % 3 - 1) * 0.016;
    }
    for (const y of [0.055, 0.465]) k.cylinder(spool, gold, [0, y, 0], 0.282, 0.012);
  }
  let bell = null, alertWing = null;
  if (referenceCat) {
    ({ bell } = createMushroomWatchpostCat({ k, figure, body,
      variant: blanketCat ? 'blanket' : 'mushroom' }));
  } else if (themeLevel === 2) {
    const feathers = k.material(0x605b85), featherEdge = k.material(0x8e81ab);
    const beak = k.material(0xddaa57);
    // Round felt crow, tucked wings and a soft beak; no sharp ears or spikes.
    k.ball(figure, feathers, [0, 0.69, 0.015], [0.24, 0.25, 0.19]);
    k.ball(figure, featherEdge, [0, 0.66, 0.17], [0.14, 0.15, 0.034]);
    k.ball(figure, feathers, [0, 0.91, 0.055], [0.24, 0.22, 0.215]);
    const tuft = k.ball(figure, feathers, [-0.09, 1.10, 0.005], [0.085, 0.09, 0.06]);
    tuft.rotation.z = 0.45;
    const tail = k.ball(figure, feathers, [0, 0.58, -0.20], [0.10, 0.05, 0.18]);
    tail.rotation.x = -0.28;
    for (const side of [-1, 1]) {
      k.ball(figure, beak, [side * 0.09, 0.52, 0.1], [0.075, 0.028, 0.095]);
      k.ball(figure, ivory, [side * 0.10, 0.965, 0.235], [0.070, 0.077, 0.027]);
      k.ball(figure, dark, [side * 0.10, 0.965, 0.258], [0.030, 0.039, 0.018]);
      k.ball(figure, k.material(0xdd9fb2), [side * 0.173, 0.904, 0.208], [0.041, 0.021, 0.016]);
      const wing = k.ball(figure, feathers, [side * 0.228, 0.75, 0.075], [0.11, 0.16, 0.075]);
      wing.rotation.z = side * 0.40;
      if (side === 1) alertWing = wing;
    }
    k.ball(figure, beak, [0, 0.872, 0.276], [0.075, 0.047, 0.095]);
    // A little hanging bell stays beside the binoculars, below the bird's eyes.
    k.box(body, gold, [0.30, 0.72, 0.015], [0.025, 0.36, 0.025]);
    k.box(body, gold, [0.36, 0.89, 0.015], [0.14, 0.025, 0.025]);
    bell = new THREE.Group(); bell.name = 'watcher-little-bell';
    bell.position.set(0.40, 0.855, 0.015); body.add(bell);
    k.ball(bell, gold, [0, -0.049, 0], [0.067, 0.065, 0.067]);
    k.cylinder(bell, gold, [0, -0.10, 0], 0.081, 0.025);
    k.ball(bell, dark, [0, -0.122, 0], [0.025, 0.023, 0.025]);
  } else if (themeLevel === 3) {
    const plush = k.material(0xf4ebdf), cheek = k.material(0xe6b3b0);
    k.ball(figure, plush, [0, 0.74, -0.055], [0.245, 0.205, 0.25]);
    k.ball(figure, ivory, [0, 0.805, 0.135], [0.215, 0.195, 0.155]);
    for (const side of [-1, 1]) {
      k.ball(figure, dark, [side * 0.095, 0.84, 0.276], [0.046, 0.061, 0.029]);
      k.ball(figure, plush, [side * 0.095 - 0.014, 0.859, 0.301], [0.012, 0.017, 0.006]);
      k.ball(figure, cheek, [side * 0.16, 0.772, 0.265], [0.038, 0.023, 0.012]);
      k.ball(figure, plush, [side * 0.135, 0.66, 0.23], [0.065, 0.065, 0.067]);
      for (let i = 0; i < 4; i++) {
        const z = -0.19 + i * 0.105;
        const leg = new THREE.Group(); leg.name = `spider-leg-${side < 0 ? 'left' : 'right'}-${i + 1}`;
        figure.add(leg);
        softThread(k, leg, plush, [
          [side * 0.16, 0.73, z], [side * 0.275, 0.69, z - 0.014],
          [side * 0.33, 0.60, z + 0.014], [side * 0.34, 0.53, z + 0.06],
        ], 0.027);
        k.ball(leg, plush, [side * 0.34, 0.53, z + 0.06], [0.033, 0.033, 0.037]);
      }
    }
    // Slightly fluffy felt silhouette rather than hair transparency layers.
    for (const [x, y, z] of [[-0.15, 0.92, 0.065], [-0.05, 0.99, 0.075], [0.085, 0.975, 0.075], [0.18, 0.915, 0.09]]) {
      k.ball(figure, plush, [x, y, z], [0.069, 0.040, 0.057]);
    }
    k.ball(figure, dark, [0, 0.752, 0.283], [0.024, 0.012, 0.011]);
    softThread(k, body, gold, [[0.255, 0.48, -0.055], [0.35, 0.64, -0.035], [0.43, 0.63, 0.015]], 0.015);
    bell = new THREE.Group(); bell.name = 'watcher-little-bell';
    bell.position.set(0.43, 0.615, 0.015); body.add(bell);
    k.ball(bell, gold, [0, -0.045, 0], [0.061, 0.065, 0.061]);
    k.cylinder(bell, gold, [0, -0.093, 0], 0.073, 0.02);
    k.ball(bell, dark, [0, -0.114, 0], [0.022, 0.022, 0.022]);
  } else if (themeLevel === 4 || themeLevel === 5) {
    const fur = k.material(0xf2e5d4), softWhite = k.material(0xfff2df);
    const pink = k.material(0xe5aeb5), olive = k.material(0x67754b);
    k.ball(figure, fur, [0, .69, -.045], [.21, .22, .19]);
    k.ball(figure, softWhite, [0, .70, .10], [.13, .16, .065]);
    k.ball(figure, fur, [0, .89, .06], [.235, .205, .205]);
    for (const side of [-1, 1]) {
      const ear = k.ball(figure, fur, [side * .17, 1.035, .035], [.095, .135, .07]);
      ear.rotation.z = -side * .28;
      const inner = k.ball(figure, pink, [side * .176, 1.034, .091], [.046, .082, .018]);
      inner.rotation.z = -side * .28;
      k.ball(figure, dark, [side * .085, .91, .246], [.035, .050, .022]);
      k.ball(figure, softWhite, [side * .085 - .008, .928, .267], [.009, .012, .006]);
      k.ball(figure, pink, [side * .152, .848, .233], [.036, .022, .015]);
      k.ball(figure, fur, [side * .19, .69, .17], [.069, .080, .066]);
      k.ball(figure, softWhite, [side * .128, .51, .13], [.073, .052, .080]);
      // Round cheek tufts and thread whiskers keep the silhouette soft.
      for (let i = 0; i < 2; i++) {
        k.ball(figure, fur, [side * (.205 + i * .015), .84 - i * .047, .12], [.052, .048, .047]);
        softThread(k, figure, k.material(0xad9c86), [[side * .15, .858 - i * .038, .25],
          [side * .26, .874 - i * .053, .247]], .005);
      }
    }
    k.ball(figure, pink, [0, .855, .259], [.025, .018, .017]);
    softThread(k, figure, fur, [[-.12, .59, -.11], [-.27, .56, -.16], [-.29, .70, -.14], [-.24, .75, -.11]], .040);
    const cap = new THREE.Group(); cap.name = themeLevel === 5 ? 'watcher-starry-sleep-cap' : 'watcher-olive-witch-hat';
    figure.add(cap);
    const capMaterial = themeLevel === 5 ? roof : olive;
    k.cylinder(cap, themeLevel === 5 ? ivory : olive, [0, 1.065, .015], themeLevel === 5 ? .235 : .265, .039);
    const hatGeometry = new THREE.ConeGeometry(.17, .30, 20, 6);
    const hatVertices = hatGeometry.attributes.position;
    for (let i = 0; i < hatVertices.count; i++) {
      const t = (hatVertices.getY(i) + .15) / .30;
      hatVertices.setX(i, hatVertices.getX(i) - (themeLevel === 5 ? .23 : .12) * t * t);
      if (themeLevel === 5) hatVertices.setY(i, hatVertices.getY(i) - .07 * t * t);
    }
    hatGeometry.computeVertexNormals();
    k.mesh(cap, hatGeometry, capMaterial, [0, 1.22, .015]);
    const capStar = starGeometry(.047);
    k.mesh(cap, capStar, gold, [-.025, 1.18, .145]);
    if (themeLevel === 5) {
      k.ball(cap, ivory, [-.235, 1.285, .015], [.04, .044, .04]);
      k.mesh(cap, capStar, gold, [-.13, 1.25, .09], [.65, .65, .65]);
    } else if (pedestal) {
      const bark = k.material(0x9b855b);
      for (let i = 0; i < 9; i++) {
        const a = i * Math.PI * 2 / 9;
        softThread(k, body, bark, [[Math.cos(a) * .219, .09, Math.sin(a) * .219],
          [Math.cos(a + .05) * .223, .26, Math.sin(a + .05) * .223],
          [Math.cos(a) * .219, .40, Math.sin(a) * .219]], .010);
      }
    }
    softThread(k, body, gold, [[.22, .50, .015], [.33, .69, .015], [.39, .70, .03]], .014);
    bell = new THREE.Group(); bell.name = 'watcher-little-bell';
    bell.position.set(.39, .68, .03); body.add(bell);
    k.ball(bell, gold, [0, -.045, 0], [.061, .065, .061]);
    k.cylinder(bell, gold, [0, -.093, 0], .073, .02);
    k.ball(bell, dark, [0, -.114, 0], [.022, .022, .022]);
  } else {
    k.ball(figure, themeLevel === 1 ? k.material(0xe18c42) : ivory, [0, 0.72, 0], [0.26, 0.26, 0.22]);
    face(k, figure, 0.79, 0.196, 1);
    for (const side of [-1, 1]) k.ball(figure, ivory, [side * 0.23, 0.58, 0.08], [0.1, 0.07, 0.07]);
    k.cylinder(figure, roof, [0, 0.94, 0], 0.29, 0.045);
    const hat = k.mesh(figure, new THREE.ConeGeometry(0.19, 0.35, 16), roof, [0.035, 1.08, 0]);
    hat.rotation.z = -0.15;
    k.mesh(figure, starGeometry(0.055), gold, [0.035, 1.075, 0.15]);
  }
  if (!referenceCat) {
    const binocularY = themeLevel === 2 ? 0.81 : themeLevel === 3 ? 0.68 : [4, 5].includes(themeLevel) ? .73 : 0.61;
    k.box(figure, gold, [0, binocularY, 0.30], [0.15, 0.035, 0.07]);
    for (const side of [-1, 1]) {
      const barrel = k.cylinder(figure, gold, [side * 0.09, binocularY, 0.31], 0.075, 0.17);
      barrel.rotation.x = Math.PI / 2;
      const lens = k.cylinder(figure, dark, [side * 0.09, binocularY, 0.407], 0.056, 0.02);
      lens.rotation.x = Math.PI / 2;
      k.ball(figure, k.material(0x8cb4ca), [side * 0.09 - 0.017, binocularY + 0.019, 0.421], [0.012, 0.014, 0.004]);
    }
  }

  const vertices = [0, 0.012, 0];
  const indices = [], count = 64;
  for (let i = 0; i <= count; i++) {
    const a = -fanAngleRad / 2 + i / count * fanAngleRad;
    vertices.push(Math.sin(a) * fanRadius, 0.012, Math.cos(a) * fanRadius);
    if (i > 0) indices.push(0, i, i + 1);
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3));
  geometry.setIndex(indices);
  const fan = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ color: 0xef786a, transparent: true, opacity: 0.12, side: THREE.DoubleSide, depthWrite: false }));
  fan.name = 'visual-fan-only';
  group.add(fan);
  const borderPoints = [new THREE.Vector3(0, 0.021, 0)];
  for (let i = 0; i <= count; i++) {
    const a = -fanAngleRad / 2 + i / count * fanAngleRad;
    borderPoints.push(new THREE.Vector3(Math.sin(a) * fanRadius, 0.021, Math.cos(a) * fanRadius));
  }
  borderPoints.push(borderPoints[0].clone());
  const border = new THREE.Line(new THREE.BufferGeometry().setFromPoints(borderPoints), new THREE.LineDashedMaterial({ color: 0xf79a89, dashSize: 0.07, gapSize: 0.035, transparent: true, opacity: 0.7 }));
  border.name = 'watcher-fan-outline';
  border.computeLineDistances(); group.add(border);
  let alertTime = 0;
  const setVisualState = ({ detected = false, visible = true } = {}) => {
    group.visible = visible;
    // A rooftop figure may be parented to a house while the fan keeps its anchor.
    body.visible = visible;
    // MeshBasicMaterial has no emissive channel: increase the existing red
    // color/coverage so a real detection reads clearly from the overhead view.
    // Each watcher owns these materials; clearing restores its original idle style.
    fan.material.color.setHex(detected ? 0xff1a14 : 0xef786a);
    fan.material.opacity = detected ? 0.50 : themeLevel === 3 ? 0.13 : 0.10;
    border.material.color.setHex(detected ? 0xff3329 : 0xf79a89);
    border.material.opacity = detected ? 0.98 : themeLevel === 3 ? 0.78 : 0.60;
    // Discrete reactions consume only server/mock detection state; no position test.
    if (bell) bell.rotation.z = detected ? -0.28 : 0;
    if (alertWing) alertWing.rotation.z = detected ? 0.82 : 0.40;
    if ([3, 4, 5].includes(themeLevel)) {
      figure.position.y = detected ? 0.035 : 0;
      figure.rotation.x = detected ? -0.075 : 0;
    }
    if (!detected) alertTime = 0;
    group.userData.detected = Boolean(detected);
  };
  const update = (deltaSeconds = 0) => {
    if (![3, 4, 5].includes(themeLevel) || !group.userData.detected || !group.visible) return;
    alertTime += Math.max(0, Number.isFinite(deltaSeconds) ? deltaSeconds : 0);
    bell.rotation.z = Math.sin(alertTime * 12) * 0.28;
    figure.position.y = 0.035 + Math.sin(alertTime * 7) * 0.012;
    border.material.opacity = 0.90 + Math.sin(alertTime * 8) * 0.08;
  };
  setVisualState();
  group.updateMatrixWorld(true);
  const bodyBounds = new THREE.Box3().setFromObject(body);
  const footHeight = new THREE.Box3().setFromObject(figure).min.y / modelScale;
  return { group, fan, border, body, figure, bell, bodyBounds, footHeight, setVisualState, update };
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
  // Concentric additive discs create a soft local halo without changing scene
  // exposure, adding shadow lights, or affecting visibility/detection rules.
  const floorGlow = new THREE.Group(); floorGlow.name = 'hourglass-floor-glow'; group.add(floorGlow);
  for (let i = 0; i < 7; i++) {
    const halo = new THREE.Mesh(new THREE.CircleGeometry(0.22 + i * 0.038, 40),
      new THREE.MeshBasicMaterial({ color: 0xffcc6d, transparent: true, opacity: 0.045 - i * 0.005,
        blending: THREE.AdditiveBlending, side: THREE.DoubleSide, depthWrite: false }));
    halo.rotation.x = -Math.PI / 2; halo.position.y = 0.008 + i * 0.0003;
    floorGlow.add(halo);
  }
  return { group, setVisualState: ({ visible = true } = {}) => { group.visible = visible; } };
}

export function createCloakModel() {
  const k = kit(), group = new THREE.Group(); group.name = 'cloak-art';
  const cloth = k.material(0x8baabb, { transparent: true, opacity: 0.45, side: THREE.DoubleSide, depthWrite: false });
  const lining = k.material(0xd8e9f1, { emissive: 0x79b5c2, emissiveIntensity: 0.15 });
  const shape = new THREE.CylinderGeometry(0.12, 0.34, 0.58, 40, 8, true, 0.25, Math.PI * 2 - 0.5);
  const positions = shape.attributes.position;
  for (let i = 0; i < positions.count; i++) {
    const x = positions.getX(i), z = positions.getZ(i), y = positions.getY(i);
    const ripple = 1 + Math.cos(Math.atan2(x, z) * 8) * 0.075;
    positions.setXYZ(i, x * ripple, y, z * ripple);
  }
  shape.computeVertexNormals();
  const skirt = k.mesh(group, shape, cloth, [0, 0.39, 0]); skirt.name = 'cloak-open-cloth';
  // Open shell: the hood has an actual opening, not an opaque face or jewel.
  const hoodShape = new THREE.SphereGeometry(1, 32, 20, 0, Math.PI * 2, .72, Math.PI - .72);
  hoodShape.rotateX(Math.PI / 2);
  const hood = k.mesh(group, hoodShape, cloth, [0, 0.79, -0.015], [0.2, 0.22, 0.19]);
  hood.name = 'cloak-hollow-hood';
  const trim = new THREE.TorusGeometry(0.145, 0.016, 8, 36);
  k.mesh(group, trim, lining, [0, 0.775, 0.168], [0.92, 1.1, 1]);
  const hem = new THREE.TorusGeometry(0.34, 0.018, 8, 48);
  const hemMesh = k.mesh(group, hem, lining, [0, 0.1, 0]); hemMesh.rotation.x = Math.PI / 2;
  const gold = k.material(0xeac77b), star = starGeometry(0.047);
  for (const [x, y, z] of [[-0.12, 0.38, 0.24], [0.17, 0.25, 0.265], [0.02, 0.54, 0.18]]) k.mesh(group, star, gold, [x, y, z]);
  for (const side of [-1, 1]) k.box(group, lining, [side * 0.045, 0.56, 0.19], [0.012, 0.16, 0.012]);
  for (const side of [-1, 1]) softThread(k, group, lining,
    [[side * .03, .68, .116], [side * .054, .49, .203], [side * .09, .10, .33]], .010);
  ring(group, 0xa6dded, 0.39, 0.014, 0.02, 0.7);
  const halo = new THREE.Mesh(new THREE.CircleGeometry(.42, 48), new THREE.MeshBasicMaterial({
    color: 0x96cfe9, transparent: true, opacity: .075, blending: THREE.AdditiveBlending,
    side: THREE.DoubleSide, depthWrite: false,
  }));
  halo.rotation.x = -Math.PI / 2; halo.position.y = .014;
  halo.name = 'cloak-floor-glow'; group.add(halo);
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
