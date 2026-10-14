import * as THREE from 'three';

function thread(k, parent, material, points, radius = .004) {
  const curve = new THREE.CatmullRomCurve3(points.map(point => new THREE.Vector3(...point)));
  return k.mesh(parent, new THREE.TubeGeometry(curve, Math.max(10, points.length * 6), radius, 6, false),
    material, [0, 0, 0]);
}

function softStar() {
  const shape = new THREE.Shape();
  for (let i = 0; i < 10; i++) {
    const angle = Math.PI / 2 + i * Math.PI / 5, radius = i % 2 ? .026 : .055;
    const x = Math.cos(angle) * radius, y = Math.sin(angle) * radius;
    if (!i) shape.moveTo(x, y); else shape.lineTo(x, y);
  }
  shape.closePath();
  return new THREE.ExtrudeGeometry(shape, { depth: .012, bevelEnabled: true,
    bevelSize: .008, bevelThickness: .008, bevelSegments: 3, steps: 1 });
}

// A bent, stuffed crown instead of the straight cone used by the other watchers.
function crookedHatGeometry() {
  const rings = [
    [0, 1.031, .006, .185], [-.006, 1.10, .002, .149],
    [-.025, 1.17, -.004, .101], [-.071, 1.228, -.009, .060],
    [-.124, 1.268, -.019, .028], [-.174, 1.284, -.027, .003],
  ];
  const positions = [], indices = [], uvs = [], sides = 32;
  rings.forEach(([x, y, z, radius], row) => {
    for (let i = 0; i <= sides; i++) {
      const angle = i / sides * Math.PI * 2;
      // Small folds follow the taper, so the hat reads as cloth at close range.
      const fold = 1 + .038 * Math.cos(angle * 5 + row * .42);
      positions.push(x + Math.cos(angle) * radius * fold,
        y + Math.sin(angle * 2) * radius * .10,
        z + Math.sin(angle) * radius * .83 * fold);
      uvs.push(i / sides, row / (rings.length - 1));
      if (row && i) {
        const a = row * (sides + 1) + i, b = a - sides - 1;
        indices.push(a - 1, a, b - 1, b - 1, a, b);
      }
    }
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geometry.setIndex(indices); geometry.computeVertexNormals();
  return geometry;
}

// The sleep cap bends down at the tip. Cross-sections turn with the stuffed
// crown rather than flattening its drooping end into a pointed witch hat.
function sleepyHatGeometry() {
  const rings = [
    [0, 1.033, .004, .189], [-.007, 1.098, .002, .168],
    [-.044, 1.158, -.002, .128], [-.111, 1.199, -.005, .089],
    [-.185, 1.207, -.003, .057], [-.251, 1.176, .004, .030],
    [-.286, 1.126, .014, .006],
  ];
  const positions = [], indices = [], uvs = [], sides = 32;
  rings.forEach(([x, y, z, radius], row) => {
    const previous = rings[Math.max(0, row - 1)];
    const next = rings[Math.min(rings.length - 1, row + 1)];
    const dx = next[0] - previous[0], dy = next[1] - previous[1];
    const length = Math.hypot(dx, dy);
    // Leave the first ring level where the cap joins its soft cuff.
    const nx = row ? dy / length : 1, ny = row ? -dx / length : 0;
    for (let i = 0; i <= sides; i++) {
      const angle = i / sides * Math.PI * 2;
      const fold = 1 + .043 * Math.cos(angle * 5 + row * .48);
      const radial = Math.cos(angle) * radius * fold;
      positions.push(x + nx * radial, y + ny * radial,
        z + Math.sin(angle) * radius * .83 * fold);
      uvs.push(i / sides, row / (rings.length - 1));
      if (row && i) {
        const a = row * (sides + 1) + i, b = a - sides - 1;
        indices.push(a - 1, a, b - 1, b - 1, a, b);
      }
    }
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geometry.setIndex(indices); geometry.computeVertexNormals();
  return geometry;
}

/**
 * Reference-style rooftop cat for the left mushroom / blanket cottages.
 * Dimensions are model-local art; the existing watcher body and roof mount own
 * the scale/placement. The lowest paws remain at .458, matching the old figure.
 */
export function createMushroomWatchpostCat({ k, figure, body, variant = 'mushroom' }) {
  const blanket = variant === 'blanket';
  figure.name = blanket ? 'binocular-blanket-cat' : 'binocular-cottage-cat';
  const fur = k.material(0xf7ebd8), cream = k.material(0xfff2dd);
  const pink = k.material(0xe8a7ae), nosePink = k.material(0xd7848f);
  const olive = k.material(0x6a812f), hatBand = k.material(blanket ? 0x293251 : 0x586a27);
  const gold = k.material(0xe5ad3e, { roughness: .67 });
  const goldRim = k.material(0xf4c761, { roughness: .53 });
  const eyes = k.material(0x30232a, { roughness: .30, bumpScale: 0 });
  const lensGlass = k.material(0x312637, { roughness: .20, bumpScale: 0 });
  const highlight = k.material(0xfff5e8, { roughness: .22, bumpScale: 0 });
  const whisker = k.material(0xb99583);

  // Squat haunches and forward paws rest on the roof; no standing waist/stalk.
  k.ball(figure, fur, [0, .659, -.034], [.248, .190, .207]).name = 'cottage-cat-crouched-body';
  k.ball(figure, cream, [0, .652, .131], [.162, .153, .076]);
  for (const side of [-1, 1]) {
    k.ball(figure, fur, [side * .176, .531, -.015], [.112, .073, .130])
      .name = `cottage-cat-roof-foot-${side}`;
    const arm = k.ball(figure, fur, [side * .217, .650, .217], [.084, .122, .086]);
    arm.rotation.z = side * .42;
    const paw = k.ball(figure, cream, [side * .218, .587, .281], [.098, .078, .104]);
    paw.rotation.z = side * .16; paw.name = `cottage-cat-binocular-paw-${side}`;
    // Two very fine stitched toe lines are legible without fur geometry noise.
    for (const offset of [-.018, .018]) thread(k, figure, k.material(0xdac7af), [
      [side * .218 + offset, .564, .367], [side * .218 + offset, .582, .378],
    ], .0024);
  }
  thread(k, figure, fur, [[-.18, .57, -.13], [-.31, .582, -.15],
    [-.365, .69, -.14], [-.342, .76, -.12], [-.289, .761, -.105]], .044)
    .name = 'cottage-cat-curled-tail';

  // Broad cheeks and side ears reproduce the plush, friendly reference face.
  k.ball(figure, fur, [0, .854, .041], [.279, .227, .225]).name = 'cottage-cat-plush-head';
  for (const side of [-1, 1]) {
    const ear = k.ball(figure, fur, [side * .207, 1.006, .027], [.098, .129, .074]);
    ear.rotation.z = -side * .30;
    const inner = k.ball(figure, pink, [side * .211, 1.006, .084], [.049, .074, .021]);
    inner.rotation.z = -side * .30;
    const eye = k.ball(figure, eyes, [side * .102, .887, .247], [.037, .055, .023]);
    eye.name = `cottage-cat-visible-eye-${side}`;
    k.ball(figure, highlight, [side * .102 - .010, .907, .268], [.010, .014, .006]);
    k.ball(figure, highlight, [side * .102 + .010, .868, .269], [.004, .005, .003]);
    k.ball(figure, pink, [side * .191, .819, .216], [.045, .022, .016]);
    k.ball(figure, cream, [side * .052, .802, .260], [.064, .035, .026]);
    k.ball(figure, fur, [side * .252, .801, .104], [.050, .048, .050]);
    for (let i = 0; i < 2; i++) thread(k, figure, whisker, [
      [side * .187, .826 - i * .033, .235],
      [side * .245, .839 - i * .040, .237],
      [side * .291, .850 - i * .047, .216],
    ], .003);
  }
  k.ball(figure, nosePink, [0, .820, .282], [.025, .018, .016]);
  thread(k, figure, whisker, [[0, .804, .284], [0, .791, .286], [-.020, .788, .280]], .003);
  thread(k, figure, whisker, [[0, .791, .286], [.020, .788, .280]], .003);

  const binoculars = new THREE.Group(); binoculars.name = 'cottage-cat-golden-binoculars';
  figure.add(binoculars);
  k.box(binoculars, gold, [0, .697, .350], [.190, .039, .101]);
  for (const side of [-1, 1]) {
    const barrel = k.cylinder(binoculars, gold, [side * .111, .703, .360], .088, .255);
    barrel.rotation.x = Math.PI / 2;
    const ocular = k.cylinder(binoculars, hatBand, [side * .111, .703, .224], .064, .023);
    ocular.rotation.x = Math.PI / 2;
    const rim = k.cylinder(binoculars, goldRim, [side * .111, .703, .487], .091, .031);
    rim.rotation.x = Math.PI / 2;
    const lens = k.cylinder(binoculars, lensGlass, [side * .111, .703, .506], .071, .012);
    lens.rotation.x = Math.PI / 2;
    k.ball(binoculars, highlight, [side * .111 - .024, .726, .514], [.013, .017, .004]);
    k.ball(binoculars, k.material(0x786581), [side * .111 + .027, .679, .514], [.020, .006, .003]);
  }

  const cap = new THREE.Group(); figure.add(cap);
  if (blanket) {
    cap.name = 'cottage-cat-floppy-quilt-sleep-cap';
    const navy = k.material(0x303e69), cuffMaterial = k.material(0x3e4c7c);
    const stitches = k.material(0xbda269);
    const cuff = k.ball(cap, cuffMaterial, [0, 1.026, .010], [.261, .050, .204]);
    cuff.rotation.z = -.065; cuff.name = 'cottage-cat-quilt-cap-cuff';
    k.mesh(cap, sleepyHatGeometry(), navy, [0, 0, 0]).name = 'cottage-cat-drooping-sleep-cap';
    const pompom = k.ball(cap, cream, [-.296, 1.108, .018], [.059, .055, .054]);
    pompom.name = 'cottage-cat-ivory-pompom';
    for (const [x, y, z, radius] of [
      [-.332, 1.117, .040, .026], [-.275, 1.132, .044, .027],
      [-.318, 1.077, .043, .024], [-.275, 1.089, .051, .023],
    ]) k.ball(cap, cream, [x, y, z], [radius, radius, radius]);
    // Deliberately matte embroidery: the house alone owns its three lights.
    for (let i = 0; i < 9; i++) {
      const angle = -.99 + i * .2475;
      const x = Math.sin(angle) * .239, z = .010 + Math.cos(angle) * .196;
      thread(k, cap, stitches, [[x - .005, 1.039, z], [x + .005, 1.024, z + .002]], .0024);
    }
    const star = k.mesh(cap, softStar(), goldRim, [.025, 1.121, .142]);
    star.rotation.z = -.15; star.name = 'cottage-cat-hat-star';
  } else {
    cap.name = 'cottage-cat-crooked-felt-witch-hat';
    const brim = k.ball(cap, olive, [0, 1.027, .010], [.321, .047, .239]);
    brim.rotation.z = -.09; brim.name = 'cottage-cat-soft-hat-brim';
    const crown = k.mesh(cap, crookedHatGeometry(), olive, [0, 0, 0]);
    crown.name = 'cottage-cat-folded-hat-crown';
    k.ball(cap, olive, [-.174, 1.284, -.027], [.013, .012, .012]);
    // A stitched green band and soft golden star tie the cat to the mossy cottage.
    thread(k, cap, hatBand, [[-.145, 1.064, .086], [-.075, 1.058, .132],
      [0, 1.053, .150], [.079, 1.047, .129], [.145, 1.041, .083]], .014);
    const star = k.mesh(cap, softStar(), goldRim, [-.006, 1.136, .119]);
    star.rotation.z = -.13; star.name = 'cottage-cat-hat-star';
  }

  // Detection animation may swing this charm; it is not a fourth progress light.
  const bell = new THREE.Group(); bell.name = 'watcher-little-bell';
  bell.position.set(.266, .589, .125); figure.add(bell);
  k.ball(bell, goldRim, [0, -.018, 0], [.028, .029, .027]);
  k.box(bell, eyes, [0, -.024, .027], [.024, .004, .002]);
  k.ball(bell, gold, [0, -.046, 0], [.009, .009, .009]);
  body.userData.figureStyle = blanket ? 'blanket-cat' : 'cottage-cat';
  return { bell, footHeight: .458 };
}
