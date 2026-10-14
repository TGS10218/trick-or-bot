// 맵 바깥 장식 모델(집·나무 등)을 레벨 테마별로 만든다. 조명·충돌·게임 좌표는 없다.

import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';

// Decorative scenery only: these models contain no lights, collision shapes,
// interaction markers, game coordinates, or state. Front is local +Z; bottom Y=0.
// The owning exterior batches their shared parts and disposes scene resources.
const PALETTES = {
  market: { house: 0x604033, roof: 0x4d354e, foliage: 0x713c29, foliageLight: 0x995633, wood: 0x684631 },
  cemetery: { house: 0x625369, roof: 0x423950, foliage: 0x48405f, foliageLight: 0x675476, wood: 0x56473e },
  workshop: { house: 0x665d49, roof: 0x295b61, foliage: 0x22494e, foliageLight: 0x3d6467, wood: 0x66533b },
  garden: { house: 0x797052, roof: 0x85394d, foliage: 0x344536, foliageLight: 0x536340, wood: 0x66513b },
  fortress: { house: 0x685b57, roof: 0x333d63, foliage: 0x293650, foliageLight: 0x4a4b70, wood: 0x645247 },
};

// Conservative swept radii include all roof overhangs, branches, and prop parts.
// Used by the exterior layout before any object is instantiated.
export const EXTERIOR_FOOTPRINTS = Object.freeze({
  house: Object.freeze({ radius: 0.85, height: 1.25 }),
  tree: Object.freeze({ radius: 0.50, height: 1.35 }),
  bush: Object.freeze({ radius: 0.35, height: 0.36 }),
  lantern: Object.freeze({ radius: 0.17, height: 0.65 }),
  prop: Object.freeze({ radius: 0.62, height: 0.85 }),
  groundDetail: Object.freeze({ radius: 0.38, height: 0.12 }),
});

function feltTexture() {
  const size = 64, data = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const n = Math.sin(x * 83.23 + y * 19.49) * 43758.5453;
    const weave = ((x % 4 < 2) === (y % 4 < 2)) ? 13 : -13;
    const value = 150 + weave + (n - Math.floor(n)) * 42;
    const i = (y * size + x) * 4;
    data[i] = data[i + 1] = data[i + 2] = value; data[i + 3] = 255;
  }
  const texture = new THREE.DataTexture(data, size, size, THREE.RGBAFormat);
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.magFilter = THREE.LinearFilter;
  texture.needsUpdate = true;
  return texture;
}

function motifGeometry(kind) {
  const shape = new THREE.Shape();
  if (kind === 'star') {
    for (let i = 0; i <= 10; i++) {
      const angle = Math.PI / 2 + i * Math.PI / 5, radius = i % 2 ? 0.23 : 0.5;
      const x = Math.cos(angle) * radius, y = Math.sin(angle) * radius;
      if (!i) shape.moveTo(x, y); else shape.lineTo(x, y);
    }
  } else if (kind === 'gable') {
    shape.moveTo(-0.5, 0); shape.lineTo(0.5, 0); shape.lineTo(0, 1); shape.closePath();
  } else if (kind === 'flag') {
    shape.moveTo(-0.5, 0.5); shape.lineTo(0.5, 0.5); shape.lineTo(0, -0.5); shape.closePath();
  } else {
    // A real crescent outline, rather than a dark disc masking a glowing moon.
    shape.absarc(0, 0, 0.5, Math.PI * 0.28, Math.PI * 1.72, false);
    shape.quadraticCurveTo(0.12, -0.22, 0.11, 0);
    shape.quadraticCurveTo(0.12, 0.22, Math.cos(Math.PI * 0.28) * 0.5, Math.sin(Math.PI * 0.28) * 0.5);
    shape.closePath();
  }
  const geometry = new THREE.ExtrudeGeometry(shape, { depth: kind === 'gable' ? 1 : 0.04, bevelEnabled: true, bevelSegments: 1, bevelSize: 0.015, bevelThickness: 0.015, curveSegments: 12, steps: 1 });
  if (kind === 'gable') geometry.translate(0, 0, -0.5);
  return geometry;
}

export function createExteriorModelKit(theme) {
  const style = theme.style || 'workshop';
  const colors = { ...PALETTES[style], trim: 0xa19475, brass: 0x93754b, window: 0xe1a355, groundDetail: theme.floor, far: theme.background, ...theme.exterior };
  const felt = feltTexture();
  const geometries = {
    soft: new RoundedBoxGeometry(1, 1, 1, 1, 0.15),
    ball: new THREE.SphereGeometry(0.5, 10, 7),
    cylinder: new THREE.CylinderGeometry(0.5, 0.5, 1, 12),
    cone: new THREE.ConeGeometry(0.5, 1, 10),
    ring: new THREE.TorusGeometry(0.43, 0.07, 5, 16),
    arc: new THREE.TorusGeometry(0.43, 0.055, 5, 12, Math.PI),
    star: motifGeometry('star'),
    crescent: motifGeometry('crescent'),
    gable: motifGeometry('gable'),
    flag: motifGeometry('flag'),
  };
  const material = (color, extra = {}) => new THREE.MeshStandardMaterial({ color, roughness: 1, metalness: 0, bumpMap: felt, bumpScale: 0.003, ...extra });
  const materials = {
    wall: material(colors.house), roof: material(colors.roof),
    roofLight: material(new THREE.Color(colors.roof).multiplyScalar(1.16)),
    foliage: material(colors.foliage), foliageLight: material(colors.foliageLight),
    wood: material(colors.wood), trim: material(colors.trim), brass: material(colors.brass),
    dark: material(0x222530), fabric: material(theme.cloth),
    warm: material(colors.window, { emissive: colors.window, emissiveIntensity: colors.windowIntensity ?? 0.34, bumpMap: null }),
    pumpkin: material(0xa7582c), cream: material(0xbab09a),
    cap: material(colors.roof), stone: material(style === 'cemetery' ? 0x76647e : colors.groundDetail),
    far: material(new THREE.Color(colors.foliage).lerp(new THREE.Color(colors.far), 0.52), { bumpMap: null }),
    farRoof: material(new THREE.Color(colors.roof).lerp(new THREE.Color(colors.far), 0.45), { bumpMap: null }),
    farWindow: material(0x917044, { emissive: 0x917044, emissiveIntensity: 0.12, bumpMap: null }),
  };
  const usedGeometries = new Set(), usedMaterials = new Set();

  const part = (parent, shape, mat, x, y, z, sx, sy, sz, rx = 0, ry = 0, rz = 0) => {
    const mesh = new THREE.Mesh(geometries[shape], materials[mat]);
    mesh.position.set(x, y, z); mesh.scale.set(sx, sy, sz); mesh.rotation.set(rx, ry, rz);
    mesh.castShadow = false; mesh.receiveShadow = true;
    usedGeometries.add(shape); usedMaterials.add(mat); parent.add(mesh);
    return mesh;
  };
  const ball = (g, m, x, y, z, sx, sy = sx, sz = sx) => part(g, 'ball', m, x, y, z, sx, sy, sz);
  const rod = (g, m, a, b, width) => {
    const start = new THREE.Vector3(...a), end = new THREE.Vector3(...b), direction = end.clone().sub(start);
    const center = start.clone().add(end).multiplyScalar(0.5);
    const mesh = part(g, 'cylinder', m, center.x, center.y, center.z, width, direction.length(), width);
    mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.normalize());
    return mesh;
  };
  const subgroup = (g, x, y, z, scale = 1) => { const child = new THREE.Group(); child.position.set(x, y, z); child.scale.setScalar(scale); g.add(child); return child; };

  function window(g, x, y, z, size = 0.22, far = false) {
    // Soft round arch and a warm four-pane window; no extra scene lighting.
    part(g, 'soft', far ? 'farWindow' : 'warm', x, y, z, size * 0.82, size, 0.018);
    ball(g, far ? 'farWindow' : 'warm', x, y + size * 0.48, z, size * 0.82, size * 0.62, 0.019);
    if (far) return;
    part(g, 'arc', 'wood', x, y + size * 0.31, z + 0.012, size * 1.05, size * 0.86, size * 0.45);
    for (const side of [-1, 1]) part(g, 'soft', 'wood', x + side * size * 0.48, y - size * 0.04, z + 0.012, 0.022, size * 0.82, 0.024);
    part(g, 'soft', 'wood', x, y, z + 0.023, 0.022, size * 1.23, 0.025);
    part(g, 'soft', 'wood', x, y + size * 0.02, z + 0.024, size * 0.9, 0.022, 0.025);
    part(g, 'soft', 'trim', x, y - size * 0.52, z + 0.02, size * 1.13, 0.043, 0.068);
  }

  function gear(g, x, y, z, size, mat = 'brass') {
    part(g, 'ring', mat, x, y, z, size, size, size * 0.28);
    for (let i = 0; i < 8; i++) {
      const angle = i * Math.PI / 4;
      part(g, 'soft', mat, x + Math.sin(angle) * size * 0.48, y + Math.cos(angle) * size * 0.48, z, size * 0.15, size * 0.2, size * 0.12, 0, 0, -angle);
    }
    for (let i = 0; i < 3; i++) part(g, 'soft', mat, x, y, z, size * 0.71, size * 0.055, size * 0.08, 0, 0, i * Math.PI / 3);
    ball(g, 'wood', x, y, z + 0.02, size * 0.16, size * 0.16, size * 0.09);
  }

  function clock(g, x, y, z, size) {
    part(g, 'cylinder', 'brass', x, y, z, size, 0.027, size, Math.PI / 2);
    part(g, 'cylinder', 'cream', x, y, z + 0.017, size * 0.83, 0.012, size * 0.83, Math.PI / 2);
    rod(g, 'wood', [x, y, z + 0.03], [x - size * 0.15, y + size * 0.2, z + 0.03], 0.012);
    rod(g, 'wood', [x, y, z + 0.03], [x + size * 0.18, y + size * 0.12, z + 0.03], 0.01);
    for (let i = 0; i < 4; i++) {
      const angle = i * Math.PI / 2;
      ball(g, 'wood', x + Math.sin(angle) * size * 0.31, y + Math.cos(angle) * size * 0.31, z + 0.03, 0.016);
    }
  }

  function pumpkin(g, x, y, z, size) {
    for (let i = 0; i < 5; i++) {
      const a = i * Math.PI * 2 / 5;
      ball(g, 'pumpkin', x + Math.cos(a) * size * 0.15, y + size * 0.38, z + Math.sin(a) * size * 0.15, size * 0.65, size * 0.72, size * 0.65);
    }
    part(g, 'cylinder', 'wood', x, y + size * 0.78, z, size * 0.09, size * 0.18, size * 0.09, 0, 0, -0.2);
  }

  function mushroom(g, x, y, z, size, spots = true) {
    part(g, 'cylinder', 'cream', x, y + size * 0.24, z, size * 0.18, size * 0.48, size * 0.18, 0, 0, -0.08);
    ball(g, 'cap', x, y + size * 0.51, z, size * 0.67, size * 0.36, size * 0.64);
    if (spots) for (let i = 0; i < 3; i++) {
      const a = i * 2.1;
      ball(g, 'cream', x + Math.cos(a) * size * 0.18, y + size * 0.645, z + Math.sin(a) * size * 0.16, size * 0.1, size * 0.035, size * 0.1);
    }
  }

  function sleepyFace(g, x, y, z, scale) {
    for (const side of [-1, 1]) {
      part(g, 'arc', 'dark', x + side * scale * 0.2, y, z, scale * 0.24, scale * 0.13, scale * 0.09, 0, 0, Math.PI);
    }
    ball(g, 'dark', x, y - scale * 0.15, z, scale * 0.06, scale * 0.08, scale * 0.025);
  }

  function roof(g, far, variant) {
    const mat = far ? 'farRoof' : 'roof';
    for (const side of [-1, 1]) part(g, 'soft', mat, side * 0.235, 0.81, 0, 0.65, 0.09, 0.86, 0, 0, -side * 0.67);
    part(g, 'soft', far ? 'farRoof' : 'trim', 0, 1.00, 0, 0.078, 0.078, 0.88);
    if (far) return;
    // Broad overlapping felt shingles, restrained enough to batch efficiently.
    for (let side of [-1, 1]) for (let row = 0; row < 3; row++) for (let col = 0; col < 4; col++) {
      part(g, 'soft', (row + col + variant) % 4 === 0 ? 'roofLight' : 'roof', side * (0.085 + row * 0.151), 0.984 - row * 0.119, -0.326 + col * 0.216, 0.224, 0.049, 0.244, 0, 0, -side * 0.67);
    }
  }

  function house(g, variant, far) {
    const wall = far ? 'far' : 'wall';
    if (style === 'garden') {
      part(g, 'cylinder', wall, 0, 0.33, 0, 0.73, 0.64, 0.69);
      ball(g, far ? 'farRoof' : 'cap', 0, 0.80, 0, 1.14, 0.48, 1.0);
      if (!far) {
        for (let i = 0; i < 7; i++) {
          const angle = i * 2.4, radius = 0.1 + (i % 3) * 0.125;
          const x = Math.cos(angle) * radius, z = Math.sin(angle) * radius * 0.86;
          const y = 0.805 + Math.sqrt(1 - (radius / 0.57) ** 2) * 0.24;
          ball(g, 'cream', x, y, z, 0.115 + (i % 2) * 0.04, 0.025, 0.10);
        }
        for (const side of [-1, 1]) rod(g, 'wood', [side * 0.28, 0.13, 0.13], [side * 0.47, 0.025, 0.27], 0.074);
      }
      window(g, 0, 0.36, 0.35, 0.29, far);
      if (!far) mushroom(g, 0.40, 0, 0.27, 0.25);
      return;
    }
    if (style === 'fortress') {
      // Lower blanket cottages repeat the functional house's textile language,
      // without its blue pad, progress lamps, or interaction badge.
      part(g, 'soft', wall, 0, .34, 0, .82, .64, .67);
      const canopy = ball(g, far ? 'farRoof' : 'roof', 0, .79, 0, 1.15, .49, .98);
      canopy.name = 'exterior-low-blanket-canopy';
      window(g, -.15, .36, .347, .23, far);
      if (far) return;
      for (let row = 0; row < 3; row++) for (const side of [-1, 1]) {
        part(g, 'soft', row % 2 ? 'trim' : 'wall', side * .362, .14 + row * .20, 0,
          .17, .185, .69);
      }
      for (let row = 0; row < 2; row++) for (let col = 0; col < 4; col++) {
        const x = -.34 + col * .225, z = -.18 + row * .36;
        const y = .91 - Math.abs(x) * .16;
        part(g, 'soft', (row + col + variant) % 4 ? 'roof' : 'roofLight', x, y, z,
          .27, .13, .40, row ? -.16 : .16, 0, -x * .2);
        part(g, 'soft', 'trim', x, y + .063, z + .12, .055, .009, .012);
      }
      part(g, 'soft', 'wood', .20, .22, .347, .24, .40, .029);
      part(g, 'arc', 'trim', .20, .42, .366, .27, .22, .13);
      ball(g, 'brass', .27, .20, .37, .024);
      part(g, 'crescent', 'brass', -.25, .852, .425, .18, .18, .15, -.22);
      part(g, 'star', 'trim', .19, .882, .425, .13, .13, .15, -.25, 0, .2);
      const sideWindow = subgroup(g, -.457, 0, -.045); sideWindow.rotation.y = -Math.PI / 2;
      window(sideWindow, 0, .34, 0, .17);
      return;
    }
    part(g, 'soft', wall, 0, 0.30, 0, 0.80, 0.56, 0.66);
    part(g, 'gable', wall, 0, 0.55, 0, 0.80, 0.40, 0.64);
    roof(g, far, variant);
    window(g, -0.17, 0.36, 0.341, 0.23, far);
    if (far) return;
    part(g, 'soft', 'wood', 0.23, 0.185, 0.342, 0.21, 0.32, 0.035);
    part(g, 'soft', 'trim', 0.23, 0.18, 0.367, 0.016, 0.27, 0.012);
    ball(g, 'brass', 0.292, 0.19, 0.376, 0.025);
    // Timber frame and stitched stone plinth soften the transition into the soil.
    for (const side of [-1, 1]) part(g, 'soft', 'wood', side * 0.373, 0.30, 0.339, 0.052, 0.55, 0.046);
    part(g, 'soft', 'wood', 0, 0.575, 0.34, 0.81, 0.055, 0.055);
    for (let i = 0; i < 5; i++) part(g, 'soft', 'stone', -0.33 + i * 0.165, 0.044, 0.342, 0.16, 0.076, 0.09);
    part(g, 'soft', 'wood', -0.27, 1.005, -0.12, 0.13, 0.31, 0.15);
    part(g, 'soft', 'trim', -0.27, 1.17, -0.12, 0.17, 0.05, 0.18);
    const sideWindow = subgroup(g, -0.412, 0, 0); sideWindow.rotation.y = -Math.PI / 2;
    window(sideWindow, 0, 0.35, 0, 0.21);
    if (style === 'workshop') {
      clock(g, 0, 0.76, 0.351, 0.21);
      gear(g, 0.37, 0.48, 0.385, 0.16);
    } else if (style === 'market') {
      // Canvas porch awning, two posts, hanging pennants; no roof lamps/pads.
      for (let i = 0; i < 4; i++) part(g, 'soft', i % 2 ? 'fabric' : 'trim', -0.285 + i * 0.19, 0.535, 0.485, 0.19, 0.034, 0.33, 0.12);
      for (const side of [-1, 1]) part(g, 'cylinder', 'wood', side * 0.35, 0.26, 0.60, 0.032, 0.51, 0.032);
      for (let i = 0; i < 5; i++) part(g, 'flag', i % 2 ? 'fabric' : 'pumpkin', -0.27 + i * 0.135, 0.47, 0.643, 0.08, 0.085, 0.05);
      pumpkin(g, -0.28, 0.05, 0.51, 0.15);
    } else if (style === 'cemetery') {
      part(g, 'crescent', 'trim', 0, 0.74, 0.351, 0.18, 0.18, 0.2);
      // Tiny sleeping ghost medallion fixed to the cottage, not a moving Boo.
      ball(g, 'cream', 0.26, 0.50, 0.37, 0.09, 0.105, 0.034);
      sleepyFace(g, 0.26, 0.505, 0.391, 0.075);
    }
  }

  function tree(g, variant, far) {
    const trunk = far ? 'far' : 'wood';
    part(g, 'cylinder', trunk, 0, 0.30, 0, 0.09, 0.60, 0.10, 0, 0, (variant % 3 - 1) * 0.07);
    if (far) {
      ball(g, 'far', 0, 0.82, 0, 0.58, 0.91, 0.53);
      return;
    }
    const leafy = style === 'market' || style === 'garden';
    const count = leafy ? 9 : 12;
    for (let i = 0; i < count; i++) {
      const angle = i * 2.4 + variant * 0.3, row = i % 3;
      const radius = leafy ? 0.13 + (i % 2) * 0.08 : 0.19 - row * 0.045;
      const y = leafy ? 0.64 + row * 0.135 : 0.57 + row * 0.24;
      ball(g, i % 4 === 0 ? 'foliageLight' : 'foliage', Math.cos(angle) * radius, y, Math.sin(angle) * radius * 0.85,
        leafy ? 0.35 : 0.29 - row * 0.025, leafy ? 0.39 : 0.42, leafy ? 0.33 : 0.30);
    }
    ball(g, 'foliageLight', 0.01, leafy ? 1.01 : 1.12, 0, leafy ? 0.37 : 0.26, leafy ? 0.31 : 0.37, 0.30);
    rod(g, 'wood', [0, 0.30, 0], [-0.19, 0.62, 0.03], 0.041);
    rod(g, 'wood', [0, 0.37, 0], [0.20, 0.68, -0.02], 0.037);
    if (style === 'fortress') part(g, 'star', 'trim', 0.12, 0.72, 0.28, 0.085, 0.085, 0.15, 0, 0, 0.2);
  }

  function bush(g, variant, far) {
    const mat = far ? 'far' : 'foliage';
    const count = far ? 3 : 6;
    for (let i = 0; i < count; i++) {
      const a = i * 2.4 + variant * 0.2;
      ball(g, !far && i % 3 === 0 ? 'foliageLight' : mat, Math.cos(a) * 0.13, 0.135 + i % 2 * 0.025, Math.sin(a) * 0.115, 0.27, 0.25 + i % 2 * 0.04, 0.25);
    }
    if (!far && style === 'garden') mushroom(g, 0.19, 0, 0.15, 0.12, false);
  }

  function lantern(g, variant, far) {
    const height = variant % 2 ? 0.57 : 0.38;
    part(g, 'cylinder', far ? 'far' : 'brass', 0, height * 0.40, 0, 0.027, height * 0.8, 0.027);
    part(g, 'soft', far ? 'far' : 'wood', 0, 0.022, 0, 0.13, 0.044, 0.13);
    part(g, 'soft', far ? 'farWindow' : 'warm', 0, height * 0.80, 0, 0.085, 0.135, 0.085);
    if (!far) {
      for (let i = 0; i < 4; i++) { const a = i * Math.PI / 2 + Math.PI / 4;
        part(g, 'cylinder', 'brass', Math.cos(a) * 0.060, height * 0.80, Math.sin(a) * 0.060, 0.012, 0.16, 0.012);
      }
      part(g, 'soft', 'brass', 0, height * 0.80 - 0.073, 0, 0.13, 0.027, 0.13);
    }
    part(g, 'cone', far ? 'farRoof' : 'roof', 0, height * 0.80 + 0.10, 0, 0.165, 0.09, 0.165);
    ball(g, far ? 'far' : 'brass', 0, height * 0.80 + 0.15, 0, 0.038);
  }

  function spool(g, x, y, z, scale = 1) {
    const child = subgroup(g, x, y, z, scale);
    part(child, 'cylinder', 'foliageLight', 0, 0.30, 0, 0.32, 0.50, 0.32);
    for (const yy of [0.07, 0.54]) {
      part(child, 'cylinder', 'wood', 0, yy, 0, 0.45, 0.10, 0.45);
      part(child, 'cylinder', 'trim', 0, yy + 0.052, 0, 0.40, 0.022, 0.40);
    }
    for (let i = 0; i < 8; i++) part(child, 'ring', i % 3 === 0 ? 'roof' : 'foliageLight', 0, 0.12 + i * 0.05, 0, 0.36, 0.36, 0.20, Math.PI / 2);
    part(child, 'cylinder', 'wood', 0, 0.599, 0, 0.085, 0.07, 0.085);
  }

  function web(g) {
    for (const side of [-1, 1]) {
      part(g, 'cylinder', 'wood', side * 0.41, 0.37, 0, 0.052, 0.74, 0.052);
      ball(g, 'trim', side * 0.41, 0.755, 0, 0.08);
    }
    // Soft yarn catenary, radial strands and sagged cross strings. All are
    // ordinary cylinders, batched with posts; no expensive translucent planes.
    const center = [0, 0.30, 0];
    const tips = [[-0.39, 0.71, 0], [-0.2, 0.62, 0], [0, 0.59, 0], [0.20, 0.62, 0], [0.39, 0.71, 0]];
    for (const tip of tips) rod(g, 'trim', center, tip, 0.009);
    for (const t of [0.38, 0.68, 1]) for (let i = 0; i < tips.length - 1; i++) {
      const a = tips[i].map((v, j) => center[j] + (v - center[j]) * t);
      const b = tips[i + 1].map((v, j) => center[j] + (v - center[j]) * t);
      const m = a.map((v, j) => (v + b[j]) * 0.5 - (j === 1 ? 0.016 : 0));
      rod(g, 'trim', a, m, 0.008); rod(g, 'trim', m, b, 0.008);
    }
    gear(g, 0.30, 0.14, 0.05, 0.23);
  }

  function prop(g, variant, far) {
    if (far) { part(g, 'soft', 'far', 0, 0.17, 0, 0.36, 0.34, 0.30); return; }
    const v = ((variant % 3) + 3) % 3;
    if (style === 'workshop') {
      if (v === 2) web(g);
      else {
        spool(g, v ? -0.16 : 0, 0, 0, v ? 0.95 : 1.15);
        if (v) spool(g, 0.22, 0, 0.08, 0.60);
        gear(g, -0.02, 0.14, 0.26, v ? 0.21 : 0.27);
      }
    } else if (style === 'market') {
      if (v === 2) {
        for (const side of [-1, 1]) part(g, 'cylinder', 'wood', side * 0.33, 0.34, 0, 0.032, 0.68, 0.032);
        for (let i = 0; i < 4; i++) part(g, 'soft', i % 2 ? 'fabric' : 'trim', -0.28 + i * 0.187, 0.67, 0, 0.195, 0.036, 0.45, 0.13);
        part(g, 'soft', 'wood', 0, 0.26, 0.05, 0.65, 0.10, 0.38);
        for (let i = 0; i < 3; i++) pumpkin(g, -0.2 + i * 0.20, 0.30, 0.07, 0.17);
        for (let i = 0; i < 4; i++) part(g, 'flag', i % 2 ? 'fabric' : 'pumpkin', -0.25 + i * 0.16, 0.61, 0.23, 0.09, 0.11, 0.04);
      } else {
        part(g, 'cylinder', 'wood', 0, 0.12, 0, 0.43, 0.24, 0.37);
        for (let i = 0; i < 4; i++) part(g, 'ring', 'trim', 0, 0.055 + i * 0.052, 0, 0.43, 0.39, 0.20, Math.PI / 2);
        pumpkin(g, -0.09, 0.18, 0.01, 0.24); pumpkin(g, 0.11, 0.18, 0.01, 0.19);
        if (v) pumpkin(g, 0.26, 0, 0.14, 0.24);
      }
    } else if (style === 'cemetery') {
      part(g, 'soft', 'stone', 0, 0.24, 0, 0.38, 0.46, 0.14);
      ball(g, 'stone', 0, 0.43, 0, 0.38, 0.32, 0.145);
      part(g, 'soft', 'wood', 0, 0.034, 0.01, 0.48, 0.068, 0.27);
      if (v === 1) part(g, 'crescent', 'trim', 0, 0.37, 0.079, 0.18, 0.18, 0.2);
      else if (v === 2) {
        ball(g, 'cream', 0, 0.35, 0.097, 0.24, 0.28, 0.07);
        for (let i = 0; i < 3; i++) ball(g, 'cream', -0.071 + i * 0.07, 0.24, 0.093, 0.09, 0.08, 0.07);
        sleepyFace(g, 0, 0.36, 0.137, 0.18);
      } else sleepyFace(g, 0, 0.38, 0.080, 0.24);
      for (let i = 0; i < 3; i++) ball(g, 'foliage', -0.20 + i * 0.17, 0.065, 0.14, 0.19, 0.12, 0.16);
    } else if (style === 'garden') {
      mushroom(g, -0.1, 0, 0, v === 1 ? 1.02 : 0.79);
      mushroom(g, 0.26, 0, 0.08, 0.4); mushroom(g, 0.06, 0, 0.25, 0.28);
      if (v === 2) {
        part(g, 'cylinder', 'wood', 0.27, 0.15, -0.10, 0.20, 0.30, 0.20);
        part(g, 'cylinder', 'trim', 0.27, 0.304, -0.10, 0.20, 0.012, 0.20);
        rod(g, 'wood', [0.25, 0.13, -0.08], [0.41, 0.025, 0.05], 0.045);
      }
    } else {
      if (v === 2) {
        // A small round cushion tower, distinct from the interactive watchers.
        for (let row = 0; row < 4; row++) {
          part(g, 'soft', row % 2 ? 'trim' : 'roof', 0, .09 + row * .145, 0,
            .46 - row * .025, .17, .43 - row * .025, 0, (row % 2 ? 1 : -1) * .10);
          part(g, 'soft', 'fabric', -.08, .09 + row * .145, .22 - row * .012,
            .08, .016, .012);
        }
        ball(g, 'roof', 0, .69, 0, .46, .24, .42);
        part(g, 'crescent', 'brass', 0, .49, .196, .14, .14, .12);
        const pennant = part(g, 'soft', 'fabric', .23, .39, .05, .18, .38, .03, 0, .35, -.12);
        pennant.name = 'star-stitched-exterior-cloth';
        part(g, 'star', 'trim', .23, .39, .07, .09, .09, .10, 0, .35, -.12);
        return;
      }
      for (let i = 0; i < 3; i++) part(g, 'soft', i % 2 ? 'trim' : 'roof', 0, 0.08 + i * 0.105, 0, 0.44 - i * 0.06, 0.12, 0.38 - i * 0.04, 0, i * 0.21);
      const blanket = part(g, 'soft', 'fabric', -0.06, 0.23, 0.14, 0.22, 0.40, 0.042, 0.18, 0, -0.15);
      blanket.name = 'folded-blanket';
      part(g, v === 1 ? 'crescent' : 'star', 'brass', -0.075, 0.245, 0.175, 0.10, 0.10, 0.1, 0.18, 0, -0.15);
      for (let i = 0; i < 5; i++) part(g, 'soft', 'trim', -0.15 + i * 0.04, 0.039, 0.107, 0.007, 0.044, 0.010, 0.18, 0, -0.15);
    }
  }

  function groundDetail(g, variant, far) {
    for (let i = 0; i < (far ? 2 : 4); i++) {
      const a = i * 2.4 + variant, radius = 0.045 + i * 0.046;
      const x = Math.cos(a) * radius, z = Math.sin(a) * radius;
      ball(g, far ? 'far' : i % 2 ? 'stone' : 'foliage', x, 0.021, z, 0.11 + i * 0.02, 0.041, 0.085);
      if (!far) {
        const blade = part(g, 'ball', style === 'market' ? 'pumpkin' : 'foliageLight', x + 0.033, 0.045, z, 0.025, 0.095, 0.015, 0, i, 0.35);
        if (style === 'market') { blade.scale.set(0.045, 0.018, 0.073); blade.position.y = 0.026; }
      }
    }
  }

  const factories = { house, tree, bush, lantern, prop, groundDetail };
  return {
    footprints: EXTERIOR_FOOTPRINTS,
    create(kind, { variant = 0, far = false } = {}) {
      if (!factories[kind]) throw new Error(`Unknown exterior model kind: ${kind}`);
      const group = new THREE.Group(); group.name = `exterior-${style}-${kind}${far ? '-far' : ''}`;
      factories[kind](group, variant, far);
      // Tilted roots, stalks and blanket hems can extend a few millimetres below
      // their authored origin. Seat the complete model on its declared ground.
      group.updateMatrixWorld(true);
      const minimum = new THREE.Box3().setFromObject(group).min.y;
      if (minimum < 0) for (const child of group.children) child.position.y -= minimum;
      return group;
    },
    // Call after all placements have been built. Shared resources in the final
    // batched scene remain alive until that scene's normal disposal pass.
    disposeUnused() {
      for (const [key, geometry] of Object.entries(geometries)) if (!usedGeometries.has(key)) geometry.dispose();
      for (const [key, mat] of Object.entries(materials)) if (!usedMaterials.has(key)) mat.dispose();
      if (![...usedMaterials].some((key) => materials[key].bumpMap === felt)) felt.dispose();
    },
  };
}
