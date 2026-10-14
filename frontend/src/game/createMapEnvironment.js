// 점유 격자(PGM)에서 벽을 뽑아 3D 벽과 바닥을 만든다. 속이 빈 장애물도 그대로 보존한다.

import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { unpackOcc } from './geometry.js';
import { cellToMap, mapBounds, toWorld } from './quarterProjection.js';

// Merge identical occupied row runs vertically. Every occupied cell is represented
// exactly once; no smoothing, dilation or filling the PGM's hollow obstacles.
export function extractMapLayout(map) {
  const occupied = unpackOcc(map);
  const rectangles = [];
  let previous = new Map();
  for (let row = 0; row < map.h; row++) {
    const next = new Map();
    for (let col = 0; col < map.w;) {
      if (!occupied[row * map.w + col]) { col++; continue; }
      const start = col;
      while (col < map.w && occupied[row * map.w + col]) col++;
      const key = `${start}:${col}`;
      const rect = previous.get(key) ?? { row, col: start, rows: 0, cols: col - start };
      if (!previous.has(key)) rectangles.push(rect);
      rect.rows++;
      next.set(key, rect);
    }
    previous = next;
  }
  // Integral image allows exact occupied-only rectangular support tests for ornaments.
  const stride = map.w + 1;
  const sum = new Uint32Array(stride * (map.h + 1));
  for (let row = 0; row < map.h; row++) {
    let line = 0;
    for (let col = 0; col < map.w; col++) {
      line += occupied[row * map.w + col];
      sum[(row + 1) * stride + col + 1] = sum[row * stride + col + 1] + line;
    }
  }
  const solid = (r0, c0, r1, c1) => {
    if (r0 < 0 || c0 < 0 || r1 >= map.h || c1 >= map.w) return false;
    return sum[(r1 + 1) * stride + c1 + 1] - sum[r0 * stride + c1 + 1]
      - sum[(r1 + 1) * stride + c0] + sum[r0 * stride + c0] === (r1 - r0 + 1) * (c1 - c0 + 1);
  };
  const candidates = [];
  for (let row = 0; row < map.h; row++) for (let col = 0; col < map.w; col++) {
    if (!occupied[row * map.w + col]) continue;
    let best;
    // Rectangular supports preserve narrow wall strips without shrinking the
    // height and length of a headstone/pumpkin to one pixel of map resolution.
    for (let rows = 1; rows <= 7; rows++) for (let cols = 1; cols <= 7; cols++) {
      if (Math.min(rows, cols) > 3 || !solid(row, col, row + rows - 1, col + cols - 1)) continue;
      const score = rows * cols * 10 + Math.max(rows, cols);
      if (!best || score > best.score) best = { row, col, rows, cols, score };
    }
    if (best) candidates.push(best);
  }
  candidates.sort((a, b) => b.score - a.score || a.row - b.row || a.col - b.col);
  const anchors = [];
  for (const candidate of candidates) {
    if (Math.max(candidate.rows, candidate.cols) < 2) continue;
    const touches = anchors.some((a) => !(candidate.col + candidate.cols <= a.col || a.col + a.cols <= candidate.col
      || candidate.row + candidate.rows <= a.row || a.row + a.rows <= candidate.row));
    if (touches) continue;
    const [x, y] = cellToMap(map, candidate.row + (candidate.rows - 1) / 2, candidate.col + (candidate.cols - 1) / 2);
    const width = candidate.cols * map.res, depth = candidate.rows * map.res;
    anchors.push({ ...candidate, x, y, width, depth, radius: Math.min(width, depth) / 2 });
  }
  return { occupied, rectangles, anchors };
}

// Procedural felt and stone relief. DataTexture keeps the builder DOM-independent
// (also usable in offline occupancy/resource tests) and needs no remote assets.
function reliefTexture(kind) {
  const size = 128;
  const pixels = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const noise = hash(x * 29 + y * 301) * 255;
    const thread = ((x % 4 < 2) === (y % 4 < 2)) ? 14 : -14;
    let value = 140 + noise * 0.24 + thread;
    if (kind === 'floor') {
      // Soft irregular pebbles with shallow seams, rather than black brick
      // grout competing with the silhouettes and glowing gameplay objects.
      const gx = x / 16, gy = y / 16;
      let nearest = Infinity, second = Infinity, stone = 0;
      for (let ny = Math.floor(gy) - 1; ny <= Math.floor(gy) + 1; ny++) {
        for (let nx = Math.floor(gx) - 1; nx <= Math.floor(gx) + 1; nx++) {
          const seed = ((nx + 8) % 8) + ((ny + 8) % 8) * 8;
          const dx = gx - nx - 0.2 - hash(seed * 9) * 0.6;
          const dy = gy - ny - 0.2 - hash(seed * 13 + 5) * 0.6;
          const d = dx * dx + dy * dy;
          if (d < nearest) { second = nearest; nearest = d; stone = seed; }
          else second = Math.min(second, d);
        }
      }
      const seam = Math.min(1, (second - nearest) / 0.045);
      value = 180 + seam * 35 + hash(stone * 29) * 18 + noise * 0.035;
    }
    const at = (y * size + x) * 4;
    pixels[at] = pixels[at + 1] = pixels[at + 2] = value;
    pixels[at + 3] = 255;
  }
  const texture = new THREE.DataTexture(pixels, size, size, THREE.RGBAFormat);
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.magFilter = THREE.LinearFilter;
  texture.needsUpdate = true;
  return texture;
}

const hash = (seed) => { const n = Math.sin(seed * 127.1 + 71.7) * 43758.5453; return n - Math.floor(n); };

// Collect repeated model parts into InstancedMeshes. Assets live only as long as
// this environment; the owning scene can dispose each unique resource once.
function createBatcher(group, materials) {
  const geometries = {
    box: new THREE.BoxGeometry(1, 1, 1),
    soft: new RoundedBoxGeometry(1, 1, 1, 1, 0.13),
    ball: new THREE.SphereGeometry(0.5, 12, 8),
    pole: new THREE.CylinderGeometry(0.5, 0.5, 1, 12),
    cone: new THREE.ConeGeometry(0.5, 1, 12),
    ring: new THREE.TorusGeometry(0.42, 0.08, 6, 16),
    arch: new THREE.TorusGeometry(0.35, 0.06, 6, 12, Math.PI),
    dome: new THREE.SphereGeometry(0.5, 14, 8, 0, Math.PI * 2, 0, Math.PI / 2),
    star: starGeometry(),
    flag: flagGeometry(),
  };
  const batches = new Map();
  const dummy = new THREE.Object3D();
  const add = (shape, material, x, y, z, sx, sy, sz, rx = 0, ry = 0, rz = 0, parent = null) => {
    const key = `${shape}:${material}`;
    if (!batches.has(key)) batches.set(key, { shape, material, matrices: [] });
    dummy.position.set(x, y, z);
    dummy.scale.set(sx, sy, sz);
    dummy.rotation.set(rx, ry, rz);
    dummy.updateMatrix();
    batches.get(key).matrices.push(parent ? dummy.matrix.clone().premultiply(parent) : dummy.matrix.clone());
  };
  const finish = () => {
    const used = new Set();
    for (const batch of batches.values()) {
      const mesh = new THREE.InstancedMesh(geometries[batch.shape], materials[batch.material], batch.matrices.length);
      batch.matrices.forEach((matrix, i) => mesh.setMatrixAt(i, matrix));
      mesh.name = `${batch.shape}-${batch.material}`;
      mesh.castShadow = mesh.receiveShadow = true;
      mesh.computeBoundingSphere();
      group.add(mesh);
      used.add(batch.shape);
    }
    for (const [name, geometry] of Object.entries(geometries)) if (!used.has(name)) geometry.dispose();
  };
  return { add, finish };
}

function starGeometry() {
  const shape = new THREE.Shape();
  for (let i = 0; i <= 10; i++) {
    const angle = Math.PI / 2 + i * Math.PI / 5;
    const r = i % 2 ? 0.22 : 0.5;
    const x = Math.cos(angle) * r, y = Math.sin(angle) * r;
    if (!i) shape.moveTo(x, y); else shape.lineTo(x, y);
  }
  return new THREE.ExtrudeGeometry(shape, { depth: 0.06, bevelEnabled: true, bevelSize: 0.02, bevelThickness: 0.02, bevelSegments: 1, steps: 1 });
}
function flagGeometry() {
  const shape = new THREE.Shape();
  shape.moveTo(-0.5, 0.5); shape.lineTo(0.5, 0.5); shape.lineTo(0, -0.5); shape.closePath();
  return new THREE.ExtrudeGeometry(shape, { depth: 0.04, bevelEnabled: false });
}

function intersectsFootprint(a, b) {
  return a.minX < b.maxX && a.maxX > b.minX && a.minZ < b.maxZ && a.maxZ > b.minZ;
}

// This subtraction affects render geometry only. The occupied cells and the
// rectangles exported by extractMapLayout remain the collision/map source.
function subtractWallReplacements(footprint, replacements, onRemoved) {
  let pieces = [footprint];
  for (const replacement of replacements) {
    pieces = pieces.flatMap((piece) => {
      if (!intersectsFootprint(piece, replacement)) return [piece];
      const cut = {
        minX: Math.max(piece.minX, replacement.minX), maxX: Math.min(piece.maxX, replacement.maxX),
        minZ: Math.max(piece.minZ, replacement.minZ), maxZ: Math.min(piece.maxZ, replacement.maxZ),
      };
      onRemoved?.(cut, replacement);
      const remaining = [];
      // Four disjoint rectangles cover precisely the portion outside the cut.
      if (piece.minX < cut.minX) remaining.push({ ...piece, maxX: cut.minX });
      if (cut.maxX < piece.maxX) remaining.push({ ...piece, minX: cut.maxX });
      if (piece.minZ < cut.minZ) remaining.push({ minX: cut.minX, maxX: cut.maxX, minZ: piece.minZ, maxZ: cut.minZ });
      if (cut.maxZ < piece.maxZ) remaining.push({ minX: cut.minX, maxX: cut.maxX, minZ: cut.maxZ, maxZ: piece.maxZ });
      return remaining;
    });
  }
  return pieces;
}

export function createMapEnvironment(map, theme, { wallReplacements = [] } = {}) {
  if (!Array.isArray(wallReplacements)) throw new TypeError('wallReplacements must be an array');
  const replacements = wallReplacements.map((replacement) => {
    if (!replacement || !['minX', 'maxX', 'minZ', 'maxZ'].every((key) => Number.isFinite(replacement[key]))) {
      throw new TypeError('wallReplacements require finite world XZ bounds');
    }
    const { id, minX, maxX, minZ, maxZ } = replacement;
    if (minX >= maxX || minZ >= maxZ) throw new RangeError('wallReplacements require positive width and depth');
    return { id, minX, maxX, minZ, maxZ };
  });
  const group = new THREE.Group();
  group.name = `map-environment-${theme.slug}`;
  const { occupied, rectangles, anchors } = extractMapLayout(map);
  const bounds = mapBounds(map);
  const felt = reliefTexture('felt');
  const floorRelief = reliefTexture('floor');
  floorRelief.repeat.set(bounds.width / 1.5, bounds.height / 1.5);
  const mat = (color, metalness = 0) => new THREE.MeshStandardMaterial({ color, roughness: metalness ? 0.57 : 0.94, metalness, bumpMap: felt, bumpScale: 0.0025 });
  const materials = {
    wall: mat(theme.wall), trim: mat(theme.trim), accent: mat(theme.accent),
    secondary: mat(theme.secondary), cloth: mat(theme.cloth),
    ivory: mat(0xe9dcc7), ink: mat(0x262332), green: mat(theme.style === 'garden' ? 0x76894d : 0x696449),
    brass: mat(theme.accent, theme.style === 'workshop' ? 0.5 : 0),
  };
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(bounds.width, bounds.height),
    new THREE.MeshStandardMaterial({ color: theme.floor, roughness: 1, map: floorRelief, bumpMap: floorRelief, bumpScale: 0.004 }));
  floor.name = 'map-floor';
  floor.rotation.x = -Math.PI / 2;
  floor.position.copy(toWorld(bounds.cx, bounds.cy));
  floor.receiveShadow = true;
  group.add(floor);
  const batch = createBatcher(group, materials);
  const add = batch.add;
  const wallRenderFootprints = [], wallRemovedFootprints = [];
  const addWall = (shape, material, x, y, z, sx, sy, sz) => {
    const footprint = { minX: x - sx / 2, maxX: x + sx / 2, minZ: z - sz / 2, maxZ: z + sz / 2 };
    const pieces = subtractWallReplacements(footprint, replacements);
    // Keep the original transforms byte-for-byte for all unaffected parts.
    if (pieces.length === 1 && pieces[0] === footprint) {
      add(shape, material, x, y, z, sx, sy, sz);
      return;
    }
    for (const piece of pieces) add(shape, material,
      (piece.minX + piece.maxX) / 2, y, (piece.minZ + piece.maxZ) / 2,
      piece.maxX - piece.minX, sy, piece.maxZ - piece.minZ);
  };
  const h = theme.wallHeight;
  for (const [rectangleIndex, rect] of rectangles.entries()) {
    const [x, y] = cellToMap(map, rect.row + (rect.rows - 1) / 2, rect.col + (rect.cols - 1) / 2);
    const width = rect.cols * map.res, depth = rect.rows * map.res;
    const footprint = { minX: x - width / 2, maxX: x + width / 2, minZ: -y - depth / 2, maxZ: -y + depth / 2 };
    const rendered = subtractWallReplacements(footprint, replacements, (cut, replacement) => {
      wallRemovedFootprints.push({ ...cut, rectangleIndex, replacementId: replacement.id });
    });
    wallRenderFootprints.push(...rendered.map((piece) => ({ ...piece, rectangleIndex })));
    // A continuous exact footprint under soft courses never advertises gaps as
    // walkable. A visual replacement fills only its declared section with a
    // house/structure, while the original occupancy stays impassable.
    addWall('box', 'wall', x, h * 0.22, -y, width, h * 0.44, depth);
    const alongX = width >= depth;
    const length = Math.max(width, depth);
    const count = Math.max(1, Math.ceil(length / 0.24));
    for (let i = 0; i < count; i++) {
      const delta = (i + 0.5) * length / count - length / 2;
      const px = x + (alongX ? delta : 0), pz = -y + (alongX ? 0 : delta);
      const sx = alongX ? length / count : width, sz = alongX ? depth : length / count;
      if (theme.style === 'market') {
        for (let course = 0; course < 2; course++) addWall('soft', course ? 'trim' : 'wall',
          px, h * (0.3 + course * 0.47), pz, sx * 0.99, h * 0.52, sz * 0.99);
      } else if (theme.style === 'fortress') {
        // Stacked, softly bowed pillow courses fit wholly inside the existing
        // occupied strip. No cloth flap extends over a walkable PGM cell.
        for (let course = 0; course < 2; course++) addWall('soft',
          (i + rect.row + rect.col + course) % 3 ? 'cloth' : 'trim',
          px, h * (.28 + course * .49), pz, sx * .99, h * .54, sz * .99);
      } else {
        for (let course = 0; course < 2; course++) addWall('soft', course && theme.style === 'cemetery' ? 'trim' : 'wall',
          px, h * (0.3 + course * 0.47), pz, sx * 0.99, h * 0.52, sz * 0.99);
      }
    }
  }

  // Each model has a unit local footprint inside [-.5, .5]. Scale/rotation
  // belong to a parent matrix, so a rotated cylinder cannot accidentally use
  // the ornament's *height* as its map depth. Length follows the occupied strip;
  // vertical size is independent of a thin PGM border's width.
  const renderedAnchors = [];
  anchors.forEach((anchor, index) => {
    const footprint = {
      minX: anchor.x - anchor.width / 2, maxX: anchor.x + anchor.width / 2,
      minZ: -anchor.y - anchor.depth / 2, maxZ: -anchor.y + anchor.depth / 2,
    };
    if (replacements.some((replacement) => intersectsFootprint(footprint, replacement))) return;
    renderedAnchors.push(anchor);
    const long = Math.max(anchor.width, anchor.depth);
    const short = Math.min(anchor.width, anchor.depth);
    const scaleX = long * 0.9, scaleZ = short * 0.88;
    const scaleY = Math.min(0.245, 0.14 + long * 0.32);
    const transform = new THREE.Matrix4().compose(
      toWorld(anchor.x, anchor.y, h * 0.65),
      new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), anchor.depth > anchor.width ? Math.PI / 2 : 0),
      new THREE.Vector3(scaleX, scaleY, scaleZ),
    );
    const seed = hash(anchor.row * map.w + anchor.col);
    const part = (shape, material, px, py, pz, sx, sy, sz, rx = 0, ry = 0, rz = 0) =>
      add(shape, material, px, py, pz, sx, sy, sz, rx, ry, rz, transform);
    if (theme.style === 'market') makeMarket(part, index, seed);
    else if (theme.style === 'cemetery') makeCemetery(part, index);
    else if (theme.style === 'workshop') makeWorkshop(part, index);
    else if (theme.style === 'garden') makeGarden(part, index);
    else makeFortress(part, index);
  });
  batch.finish();
  // Some theme palettes are unused; don't strand disposable materials.
  const usedMaterials = new Set();
  group.traverse((node) => { if (node.material) usedMaterials.add(node.material); });
  for (const material of Object.values(materials)) if (!usedMaterials.has(material)) material.dispose();
  group.userData = {
    theme: theme.id,
    occupiedCellCount: occupied.reduce((sum, value) => sum + value, 0),
    wallRectangles: rectangles.map((rect) => ({ ...rect })),
    wallReplacements: replacements,
    wallRenderFootprints,
    wallRemovedFootprints,
    // These are deterministic display anchors, not game objects or colliders.
    decorationAnchors: renderedAnchors.map(({ row, col, rows, cols, x, y, width, depth, radius }) => ({ row, col, rows, cols, x, y, width, depth, radius })),
    drawBatches: group.children.filter((child) => child.isInstancedMesh).length,
  };
  return group;
}

function pumpkin(part, x, y, z, size = 1) {
  for (let lobe = 0; lobe < 7; lobe++) {
    const angle = lobe * Math.PI * 2 / 7;
    part('ball', 'accent', x + Math.cos(angle) * size * 0.16, y, z + Math.sin(angle) * size * 0.16,
      size * 0.4, size * 0.62, size * 0.4);
  }
  part('pole', 'green', x, y + size * 0.36, z, size * 0.1, size * 0.2, size * 0.1, 0, 0, -0.2);
}

function makeMarket(part, index, seed) {
  // Pumpkin-topped fence posts alternate with padded harvest boxes.
  if (index % 3) {
    part('soft', 'trim', 0, 0.42, 0, 0.32, 0.85, 0.32);
    part('soft', 'cloth', 0, 0.34, 0.19, 0.47, 0.07, 0.055);
    pumpkin(part, 0, 1.04, 0, 0.8);
    part('flag', index % 2 ? 'cloth' : 'accent', 0, 0.65, 0.2, 0.45, 0.45, 0.5);
  } else {
    part('soft', 'wall', 0, 0.26, 0, 0.79, 0.5, 0.79);
    for (const sign of [-1, 1]) {
      part('soft', 'trim', 0, 0.2, sign * 0.35, 0.92, 0.16, 0.12);
      part('soft', 'trim', 0, 0.45, sign * 0.35, 0.92, 0.16, 0.12);
      part('soft', 'trim', sign * 0.35, 0.35, 0, 0.12, 0.7, 0.89);
      part('soft', 'trim', 0, 0.29, sign * 0.42, 0.72, 0.09, 0.05, 0, 0, sign * 0.4);
    }
    pumpkin(part, 0, 0.69, 0, 0.76 + seed * 0.06);
  }
}

function sleepyFace(part, y, z, size = 1) {
  for (const sign of [-1, 1]) {
    part('arch', 'ink', sign * 0.14 * size, y, z, 0.18 * size, 0.16 * size, 0.15 * size, 0, 0, Math.PI);
    part('ball', 'accent', sign * 0.22 * size, y - 0.12 * size, z - 0.015, 0.12 * size, 0.055 * size, 0.04 * size);
  }
  part('ball', 'ink', 0, y - 0.13 * size, z, 0.07 * size, 0.08 * size, 0.03 * size);
}

function makeCemetery(part, index) {
  part('soft', 'secondary', 0, 0.08, 0, 0.96, 0.16, 0.91);
  if (index % 5 === 1) {
    part('ball', 'ivory', 0, 0.72, 0, 0.79, 0.88, 0.62);
    for (const sign of [-1, 1]) {
      part('ball', 'ivory', sign * 0.32, 0.5, 0, 0.28, 0.26, 0.31);
      part('ball', 'ivory', sign * 0.22, 0.28, 0, 0.24, 0.26, 0.38);
    }
    sleepyFace(part, 0.78, 0.315, 0.8);
  } else {
    part('soft', 'trim', 0, 0.48, 0, 0.73, 0.82, 0.42);
    part('ball', 'trim', 0, 0.87, 0, 0.73, 0.65, 0.42);
    part('soft', 'wall', 0, 0.43, 0.225, 0.56, 0.58, 0.03);
    sleepyFace(part, 0.66, 0.25);
    part('ball', 'green', -0.22, 0.18, 0.28, 0.25, 0.19, 0.29);
    part('star', 'accent', 0.2, 0.2, 0.32, 0.2, 0.2, 0.11, 0, 0, 0.2);
  }
}

function makeWorkshop(part, index) {
  if (index % 3 === 0) {
    // Cloth-faced little clock with separate hands and brass hour studs.
    part('soft', 'wall', 0, 0.24, 0, 0.87, 0.43, 0.73);
    part('pole', 'brass', 0, 0.82, 0, 0.88, 0.29, 0.88, Math.PI / 2);
    part('pole', 'ivory', 0, 0.82, 0.16, 0.74, 0.04, 0.74, Math.PI / 2);
    for (let tick = 0; tick < 12; tick++) {
      const angle = tick * Math.PI / 6;
      part('ball', 'ink', Math.sin(angle) * 0.3, 0.82 + Math.cos(angle) * 0.3, 0.2, 0.045, 0.045, 0.025);
    }
    part('soft', 'ink', 0, 0.93, 0.205, 0.03, 0.23, 0.025);
    part('soft', 'ink', 0.1, 0.87, 0.21, 0.23, 0.033, 0.025, 0, 0, 0.4);
    part('ball', 'brass', 0, 0.82, 0.22, 0.08, 0.08, 0.04);
    gear(part, -0.27, 0.27, 0.37, 0.31);
  } else {
    // Spool posts replace the market's fence post silhouette.
    part('pole', 'trim', 0, 0.18, 0, 0.86, 0.2, 0.86);
    part('pole', 'wall', 0, 0.55, 0, 0.59, 0.65, 0.59);
    for (let k = 0; k < 5; k++) part('ring', 'secondary', 0, 0.35 + k * 0.1, 0, 0.59, 0.59, 0.25, Math.PI / 2);
    part('pole', 'trim', 0, 0.91, 0, 0.86, 0.18, 0.86);
    if (index % 3 === 1) {
      part('ball', 'ivory', 0, 1.22, 0, 0.55, 0.46, 0.5);
      for (const sign of [-1, 1]) {
        part('ball', 'ink', sign * 0.11, 1.25, 0.24, 0.13, 0.16, 0.065);
        for (let leg = 0; leg < 3; leg++) part('soft', 'ivory', sign * 0.26, 1.06, -0.13 + leg * 0.13, 0.25, 0.08, 0.08, 0, 0, sign * 0.55);
      }
    } else gear(part, 0, 1.05, 0, 0.53);
  }
}

function gear(part, x, y, z, size) {
  part('ring', 'brass', x, y, z, size, size, size * 0.7);
  for (let tooth = 0; tooth < 8; tooth++) {
    const angle = tooth * Math.PI / 4;
    part('soft', 'brass', x + Math.sin(angle) * size * 0.45, y + Math.cos(angle) * size * 0.45, z,
      size * 0.2, size * 0.23, size * 0.15, 0, 0, -angle);
  }
}

function makeGarden(part, index) {
  part('soft', 'trim', 0, 0.18, 0, 0.95, 0.35, 0.89);
  for (const sign of [-1, 1]) {
    part('pole', 'wall', sign * 0.36, 0.22, 0, 0.19, 0.79, 0.19, Math.PI / 2);
    part('ball', 'green', sign * 0.29, 0.4, 0.18, 0.36, 0.16, 0.2, 0, sign * 0.6, sign * 0.4);
  }
  part('pole', 'ivory', 0, 0.66, 0, 0.24, 0.68, 0.24, 0, 0, index % 2 ? 0.07 : -0.08);
  part('dome', index % 4 === 0 ? 'cloth' : 'accent', 0, 0.96, 0, 0.87, 0.68, 0.87);
  part('ball', 'ivory', 0, 0.96, 0, 0.78, 0.055, 0.78);
  for (let dot = 0; dot < 5; dot++) {
    const angle = dot * Math.PI * 2 / 5;
    part('ball', index % 4 === 0 ? 'accent' : 'ivory', Math.cos(angle) * 0.25, 1.2, Math.sin(angle) * 0.25, 0.14, 0.06, 0.14);
  }
  part('ball', 'ivory', 0, 1.3, 0, 0.16, 0.06, 0.15);
  for (const sign of [-1, 1]) {
    part('ball', 'ink', sign * 0.063, 0.68, 0.119, 0.035, 0.05, 0.025);
    part('ball', 'secondary', sign * 0.3, 0.35, -0.25, 0.28, 0.35, 0.24);
  }
}

function makeFortress(part, index) {
  for (let layer = 0; layer < 2; layer++) {
    part('soft', layer === 0 ? 'trim' : 'cloth', 0, 0.26 + layer * 0.39, 0, 0.89, 0.44, 0.84);
    part('ring', 'accent', 0, 0.26 + layer * 0.39, 0.415, 0.11, 0.11, 0.06);
    // Embroidered dashed seam remains a tiny surface detail.
    for (const sign of [-1, 1]) for (let stitch = 0; stitch < 4; stitch++) {
      part('soft', 'trim', -0.3 + stitch * 0.2, 0.26 + layer * 0.39 + sign * 0.15, 0.425, 0.07, 0.016, 0.015);
    }
  }
  if (index % 3 === 0) {
    // A rolled blanket has a visible spiral and a cloth tie, not a stone cap.
    part('pole', 'trim', 0, .82, 0, .67, .69, .66);
    part('ball', 'trim', 0, 1.13, 0, .67, .22, .66);
    for (const size of [.49, .29, .11]) part('ring', 'secondary', 0, 1.24, 0,
      size, size, .065, Math.PI / 2);
    part('ring', 'cloth', 0, .88, 0, .68, .68, .13, Math.PI / 2);
  } else if (index % 3 === 1) {
    part('star', 'accent', 0, 0.76, 0.43, 0.48, 0.48, 0.11, 0, 0, 0.17);
  } else if (index % 2) {
    // A crescent with a cloth-colored inset, both inside the same padded block.
    part('ball', 'accent', 0, 0.72, 0.43, 0.44, 0.44, 0.04);
    part('ball', 'cloth', 0.095, 0.8, 0.454, 0.34, 0.36, 0.04);
  } else {
    // Ghost embroidered on a short blanket banner; the entire cloth and face
    // stay within the same occupied-only unit footprint as the cushions.
    part('soft', 'cloth', 0, .49, .426, .45, .66, .045);
    part('flag', 'accent', 0, .14, .429, .43, .18, .07);
    part('ball', 'trim', 0, .54, .459, .25, .30, .028);
    for (const sign of [-1, 1]) {
      part('ball', 'trim', sign * .082, .42, .459, .11, .09, .028);
      part('ball', 'ink', sign * .045, .57, .475, .03, .043, .015);
    }
  }
}
