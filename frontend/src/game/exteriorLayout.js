// 맵 바깥 장식의 배치 계획. 지도 영역과 기능 오브젝트 자리는 보호하고, 군집은 결정적으로 만든다.

// Exterior art is deliberately independent of occupancy, gameplay and ROS. The
// entire PGM rectangle is protected: openings in its irregular wall perimeter
// must never be mistaken for an invitation to decorate an internal passage.
// Coordinates here already use Three.js X=x, Z=-y (quarterProjection.js).
export const DEFAULT_EXTERIOR_FOOTPRINTS = Object.freeze({
  house: Object.freeze({ radius: 0.85, height: 1.25 }),
  tree: Object.freeze({ radius: 0.5, height: 1.35 }),
  bush: Object.freeze({ radius: 0.35, height: 0.36 }),
  lantern: Object.freeze({ radius: 0.17, height: 0.65 }),
  prop: Object.freeze({ radius: 0.62, height: 0.85 }),
  groundDetail: Object.freeze({ radius: 0.38, height: 0.12 }),
});

const SIDES = ['west', 'east', 'north', 'south'];
const clamp = (value, lo, hi) => Math.min(hi, Math.max(lo, value));
const distanceToBox = (x, z, box) => Math.hypot(
  x - clamp(x, box.minX, box.maxX), z - clamp(z, box.minZ, box.maxZ),
);
const expand = (box, amount) => ({
  minX: box.minX - amount, maxX: box.maxX + amount,
  minZ: box.minZ - amount, maxZ: box.maxZ + amount,
});

function validateBox(box, label) {
  if (!['minX', 'maxX', 'minZ', 'maxZ'].every(key => Number.isFinite(box[key]))
    || box.minX > box.maxX || box.minZ > box.maxZ) throw new TypeError(`Invalid ${label} bounds`);
}

function validateExclusions(exclusions) {
  for (const exclusion of exclusions) {
    if ('radius' in exclusion) {
      if (![exclusion.x, exclusion.z, exclusion.radius].every(Number.isFinite) || exclusion.radius < 0) {
        throw new TypeError('Exterior circle exclusions require finite world x, z and nonnegative radius');
      }
    } else validateBox(exclusion, 'exterior exclusion');
  }
}

// Accepts only explicit, already-normalized render footprints. In particular,
// this module does not invent session fields for treat houses or watchers.
export function isExteriorPlacementSafe(placement, bounds, exclusions = [], clearance = 0.12) {
  if (distanceToBox(placement.x, placement.z, expand(bounds, clearance)) <= placement.radius) return false;
  return exclusions.every(exclusion => ('radius' in exclusion
    ? Math.hypot(placement.x - exclusion.x, placement.z - exclusion.z) > placement.radius + exclusion.radius + clearance
    : distanceToBox(placement.x, placement.z, expand(exclusion, clearance)) > placement.radius));
}

function randomSequence(seed) {
  let state = seed >>> 0;
  return () => {
    state += 0x6D2B79F5;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Art-only settings: borderGap, nearSpacing, clusterSpacing, extent, seed and
 * footprints (conservative radius/height of each unit-scale model). No game
 * coordinate, detection radius or collision object is created by this plan.
 */
export function planExterior(map, settings = {}, exclusions = []) {
  if (![map.w, map.h, map.res, map.ox, map.oy].every(Number.isFinite)
    || map.w <= 0 || map.h <= 0 || map.res <= 0) throw new TypeError('Exterior needs valid session map bounds');
  validateExclusions(exclusions);
  const bounds = {
    minX: map.ox, maxX: map.ox + map.w * map.res,
    minZ: -(map.oy + map.h * map.res), maxZ: -map.oy,
  };
  const footprints = { ...DEFAULT_EXTERIOR_FOOTPRINTS, ...settings.footprints };
  for (const [kind, footprint] of Object.entries(footprints)) {
    if (![footprint.radius, footprint.height].every(Number.isFinite) || footprint.radius <= 0 || footprint.height <= 0) {
      throw new TypeError(`Invalid exterior ${kind} model footprint`);
    }
  }
  const borderGap = Math.max(0.12, settings.borderGap ?? 0.16);
  const nearSpacing = Math.max(0.35, settings.nearSpacing ?? 0.58);
  const clusterSpacing = Math.max(1.8, settings.clusterSpacing ?? 2.5);
  const extent = Math.max(8, settings.extent ?? 10);
  const foregroundLowZone = { minZ: bounds.maxZ, maxDistance: 2.8, maxHeight: 0.35 };
  const random = randomSequence(settings.seed ?? 8131);
  const range = (lo, hi) => lo + random() * (hi - lo);
  const placements = [];
  let candidateCounter = 0;

  function place(kind, x, z, scale, yaw, band, side, cluster) {
    const footprint = footprints[kind];
    if (band === 'near') scale = Math.min(scale, foregroundLowZone.maxHeight / footprint.height);
    // The camera follows with a +Z offset. Keep the whole southern belt low,
    // including the lower corners of objects placed along the west/east sides.
    if (z + footprint.radius * scale >= foregroundLowZone.minZ
      && distanceToBox(x, z, bounds) - footprint.radius * scale < foregroundLowZone.maxDistance) {
      scale = Math.min(scale, foregroundLowZone.maxHeight / footprint.height);
    }
    const candidate = {
      kind, x, z, scale, yaw, band, side, cluster, far: band === 'far',
      radius: footprint.radius * scale, maxHeight: footprint.height * scale,
      // Advance even if a reservation rejects this candidate, so unrelated
      // houses/props do not change their model variant when an exclusion grows.
      variant: candidateCounter++ % 12,
    };
    if (!isExteriorPlacementSafe(candidate, bounds, exclusions, borderGap)) return null;
    placements.push(candidate);
    return candidate;
  }

  function sidePoint(side, t, outward) {
    if (side === 'west' || side === 'east') return {
      x: side === 'west' ? bounds.minX - outward : bounds.maxX + outward,
      z: bounds.minZ + t * (bounds.maxZ - bounds.minZ),
    };
    return {
      x: bounds.minX + t * (bounds.maxX - bounds.minX),
      z: side === 'north' ? bounds.minZ - outward : bounds.maxZ + outward,
    };
  }
  const sideLength = side => side === 'west' || side === 'east'
    ? bounds.maxZ - bounds.minZ : bounds.maxX - bounds.minX;
  const inwardYaw = side => ({ west: Math.PI / 2, east: -Math.PI / 2, north: 0, south: Math.PI })[side];

  // Low irregular clusters soften the straight board edge without making a
  // trail of bright points that could be mistaken for collectible guidance.
  for (const side of SIDES) {
    const count = Math.max(3, Math.ceil(sideLength(side) / nearSpacing));
    for (let i = 0; i < count; i++) {
      const t = (i + range(0.2, 0.8)) / count;
      const choice = random();
      const kind = choice < 0.56 ? 'bush' : choice < 0.86 ? 'groundDetail' : 'prop';
      const scale = kind === 'prop' ? range(0.22, 0.34) : range(0.55, 0.9);
      const point = sidePoint(side, t, borderGap + footprints[kind].radius * scale + range(0.06, 0.42));
      place(kind, point.x, point.z, scale, range(-Math.PI, Math.PI), 'near', side, `edge-${side}-${i}`);
      const low = sidePoint(side, clamp(t + range(-0.025, 0.025), 0, 1), range(0.9, 1.3));
      place('groundDetail', low.x, low.z, range(0.6, 1.1), range(-Math.PI, Math.PI), 'near', side, `edge-${side}-${i}`);
    }
  }

  // Fill all four corners too, where side-only rows would leave triangular
  // bare patches. These remain short even at the camera-facing corners.
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
    const x = sx < 0 ? bounds.minX : bounds.maxX;
    const z = sz < 0 ? bounds.minZ : bounds.maxZ;
    for (let i = 0; i < 3; i++) {
      const angle = range(0.3, Math.PI / 2 - 0.3);
      const distance = range(0.65, 1.45);
      place(i === 1 ? 'groundDetail' : 'bush', x + sx * Math.cos(angle) * distance,
        z + sz * Math.sin(angle) * distance, range(0.55, 0.85), range(-Math.PI, Math.PI),
        'near', 'corner', `corner-${sx}-${sz}`);
    }
  }

  // Each neighbourhood consists of a house, irregular vegetation and one
  // subdued lantern/prop. Units face roughly toward the map; no game markers.
  for (const side of SIDES) {
    const count = Math.max(2, Math.ceil(sideLength(side) / clusterSpacing));
    for (let i = 0; i < count; i++) {
      const t = (i + range(0.2, 0.8)) / count;
      const scale = range(0.66, 0.91);
      const outward = (side === 'south' ? 3.25 : range(1.05, 1.75)) + footprints.house.radius * scale;
      const center = sidePoint(side, t, outward);
      const cluster = `village-${side}-${i}`;
      place('house', center.x, center.z, scale, inwardYaw(side) + range(-0.28, 0.28), 'mid', side, cluster);
      for (let n = 0; n < 4; n++) {
        const angle = range(-Math.PI, Math.PI);
        const distance = range(0.64, 1.1);
        place('bush', center.x + Math.cos(angle) * distance, center.z + Math.sin(angle) * distance,
          range(0.8, 1.3), range(-Math.PI, Math.PI), 'mid', side, cluster);
      }
      const tangent = side === 'west' || side === 'east' ? { x: 0, z: 1 } : { x: 1, z: 0 };
      place('prop', center.x + tangent.x * range(0.85, 1.15), center.z + tangent.z * range(0.85, 1.15),
        range(0.52, 0.74), inwardYaw(side) + range(-0.55, 0.55), 'mid', side, cluster);
      const lamp = sidePoint(side, t - 0.035, outward - 0.65);
      place('lantern', lamp.x, lamp.z, range(0.6, 0.85), range(-0.2, 0.2), 'mid', side, cluster);
      const tree = sidePoint(side, t + range(-0.06, 0.06), outward + range(0.6, 1.15));
      place('tree', tree.x, tree.z, range(0.8, 1.2), range(-Math.PI, Math.PI), 'mid', side, cluster);
    }
  }

  // Two uneven belts extend around the corners as well as the sides. Far
  // models use the renderer's lower-detail variant and never cast shadows.
  for (let belt = 0; belt < 2; belt++) {
    const inset = 3.8 + belt * 2.2;
    const expanded = expand(bounds, inset);
    for (const side of SIDES) {
      const length = side === 'west' || side === 'east'
        ? expanded.maxZ - expanded.minZ : expanded.maxX - expanded.minX;
      const count = Math.ceil(length / 1.7);
      for (let i = 0; i < count; i++) {
        const t = (i + range(0.18, 0.82)) / count;
        const outward = inset + range(-0.35, 0.65);
        const point = sidePoint(side, t, outward);
        // Extend tangentially beyond the map bounds to continue the skyline at corners.
        if (side === 'west' || side === 'east') point.z = expanded.minZ + t * length;
        else point.x = expanded.minX + t * length;
        const kind = random() < 0.28 ? 'house' : 'tree';
        place(kind, point.x, point.z, range(0.65, 1.18), range(-0.4, 0.4) + inwardYaw(side),
          'far', side, `skyline-${belt}-${side}-${i}`);
      }
    }
  }

  return {
    bounds, groundBounds: expand(bounds, extent), placements, foregroundLowZone,
    borderGap, seed: settings.seed ?? 8131,
    boundaryPolicy: 'protect-full-map-rectangle',
    exclusionCount: exclusions.length,
  };
}
