import * as THREE from 'three';

// An art-only skin for the left level 5 watchpost. Its local measurements never
// change the pad, webcam anchor, wall occupancy or interaction rules.
const CAT_FOOTING = [0, 1.205, -.04];

function thread(k, parent, material, points, radius = .008) {
  const curve = new THREE.CatmullRomCurve3(points.map(point => new THREE.Vector3(...point)));
  return k.mesh(parent, new THREE.TubeGeometry(curve, Math.max(10, points.length * 5), radius, 6, false),
    material, [0, 0, 0]);
}

function archGeometry(width, height, depth) {
  const r = width / 2, shoulder = height - r, outline = new THREE.Shape();
  outline.moveTo(-r, 0); outline.lineTo(r, 0); outline.lineTo(r, shoulder);
  outline.absarc(0, shoulder, r, 0, Math.PI, false); outline.lineTo(-r, 0);
  return new THREE.ExtrudeGeometry(outline, { depth, bevelEnabled: true,
    bevelSize: .015, bevelThickness: .012, bevelSegments: 3, curveSegments: 20, steps: 1 });
}

function starGeometry(radius = .09) {
  const shape = new THREE.Shape();
  for (let i = 0; i < 10; i++) {
    const a = Math.PI / 2 + i * Math.PI / 5, r = radius * (i % 2 ? .47 : 1);
    const x = Math.cos(a) * r, y = Math.sin(a) * r;
    if (i === 0) shape.moveTo(x, y); else shape.lineTo(x, y);
  }
  shape.closePath();
  return new THREE.ExtrudeGeometry(shape, { depth: .014, bevelEnabled: true,
    bevelSize: .009, bevelThickness: .009, bevelSegments: 3, steps: 1 });
}

function crescentGeometry() {
  const shape = new THREE.Shape(), radius = .10;
  shape.absarc(0, 0, radius, Math.PI * .27, Math.PI * 1.73, false);
  shape.quadraticCurveTo(radius * .16, -radius * .40, radius * .21, 0);
  shape.quadraticCurveTo(radius * .16, radius * .40,
    Math.cos(Math.PI * .27) * radius, Math.sin(Math.PI * .27) * radius);
  shape.closePath();
  return new THREE.ExtrudeGeometry(shape, { depth: .016, bevelEnabled: true,
    bevelSize: .008, bevelThickness: .007, bevelSegments: 3, steps: 1 });
}

function curtainGeometry(points) {
  const shape = new THREE.Shape();
  points.forEach(([x, y], index) => index ? shape.lineTo(x, y) : shape.moveTo(x, y));
  shape.closePath();
  return new THREE.ExtrudeGeometry(shape, { depth: .035, bevelEnabled: true,
    bevelSize: .025, bevelThickness: .017, bevelSegments: 4, curveSegments: 16, steps: 1 });
}

function duvetGeometry() {
  // Squared, softly drooping blanket, distinct from the garden's mushroom cap.
  // The top stays broad and almost flat, while the outer skirt folds down over
  // the wall. It is one continuous fabric surface with UVs for the felt texture.
  const geometry = new THREE.SphereGeometry(1, 48, 24);
  const position = geometry.attributes.position;
  for (let i = 0; i < position.count; i++) {
    const x = position.getX(i), y = position.getY(i), z = position.getZ(i);
    const a = Math.atan2(z, x), r = Math.hypot(x, z);
    const roundedSquare = value => Math.sign(value) * Math.abs(value) ** .67;
    const edge = r ** 5, fold = Math.sin(a * 7 + .4) * .012 * edge;
    const top = y >= 0 ? .10 * Math.sqrt(Math.max(0, y)) - .075 * edge : y * .038 - .075 * edge;
    position.setXYZ(i, roundedSquare(Math.cos(a)) * .745 * r,
      top + fold, roundedSquare(Math.sin(a)) * .586 * r);
  }
  geometry.computeVertexNormals();
  return geometry;
}

function glowTexture() {
  const size = 64, pixels = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const r = Math.hypot((x + .5 - size / 2) / (size / 2), (y + .5 - size / 2) / (size / 2));
    pixels.set([255, 255, 255, Math.round(Math.max(0, 1 - r) ** 2.25 * 255)], (y * size + x) * 4);
  }
  const texture = new THREE.DataTexture(pixels, size, size); texture.needsUpdate = true;
  return texture;
}

/** Navy quilt fortress and roof bedding inspired by the supplied level 5 image. */
export function createBlanketWatchpostHouse({ k, house }) {
  const cottage = new THREE.Group(); cottage.name = 'reference-blanket-watchpost-cottage'; house.add(cottage);
  const navy = k.material(0x47547f), blue = k.material(0x536692), midnight = k.material(0x303c61);
  const ivory = k.material(0xf0dec1), cream = k.material(0xd9c39e), threadGold = k.material(0xc8ae78);
  const gold = k.material(0xf1c557), timber = k.material(0x9b754a), bark = k.material(0x6c5037);
  const dark = k.material(0x302939);
  const progressMaterial = () => k.material(0x493d28, {
    emissive: 0xffc747, emissiveIntensity: 0, roughness: .7,
  }).clone();

  // Solid enclosure replaces the clipped fence span; no empty doorway is cut
  // through the original occupancy map. Padded facades soften its silhouette.
  const core = k.box(cottage, navy, [0, .475, .025], [1.21, .83, .98]);
  core.name = 'reference-fortress-solid-quilt-core';
  k.box(cottage, midnight, [0, .115, .025], [1.245, .15, 1.025]).name = 'reference-fortress-quilt-base';
  for (const side of [-1, 1]) {
    const bolster = k.box(cottage, ivory, [side * .565, .47, .025], [.13, .81, .99]);
    bolster.name = 'reference-fortress-ivory-corner-bolster';
    for (let row = 0; row < 3; row++) for (let column = 0; column < 4; column++) {
      const panel = k.box(cottage, (row + column) % 3 ? navy : blue,
        [side * .626, .215 + row * .232, -.305 + column * .218], [.025, .211, .198]);
      panel.name = 'reference-fortress-side-quilt-square';
    }
  }
  // The visible front-left wall keeps its quilting under the round window.
  for (let row = 0; row < 3; row++) for (let column = 0; column < 2; column++) {
    const panel = k.box(cottage, (row + column) % 2 ? navy : blue,
      [-.475 + column * .195, .235 + row * .23, .526], [.174, .204, .035]);
    panel.name = 'reference-fortress-front-quilt-square';
  }
  for (let i = 0; i < 9; i++) {
    k.box(cottage, threadGold, [-.559 + i * .052, .807, .551], [.024, .008, .009]);
    k.box(cottage, threadGold, [-.558, .145 + i * .073, .551], [.008, .027, .009]);
  }

  const door = k.mesh(cottage, archGeometry(.35, .69, .037), timber, [.255, .074, .542]);
  door.name = 'treat-door-facing-local-positive-z';
  door.userData.thresholdLocal = [.255, .074, .605];
  for (let i = -1; i <= 1; i++) k.box(cottage, bark, [.255 + i * .084, .316, .587], [.01, .44, .008]);
  k.ball(cottage, gold, [.382, .316, .603], [.025, .027, .022]);
  k.box(cottage, ivory, [.255, .06, .625], [.455, .075, .23]).name = 'reference-fortress-doorstep';
  const doorLight = k.mesh(cottage, starGeometry(.085), progressMaterial(), [.255, .563, .614]);
  doorLight.name = 'progress-door-light';
  thread(k, cottage, threadGold, [[.255, .747, .606], [.255, .684, .624], [.255, .649, .625]], .005);

  const window = k.ball(cottage, progressMaterial(), [-.375, .542, .572], [.126, .151, .025]);
  window.name = 'progress-window-light';
  k.mesh(cottage, new THREE.TorusGeometry(1, .115, 8, 32), ivory,
    [-.375, .542, .589], [.139, .164, .037]).name = 'reference-fortress-round-window-frame';
  k.box(cottage, cream, [-.375, .542, .614], [.018, .28, .020]);
  k.box(cottage, cream, [-.375, .542, .614], [.238, .018, .020]);
  k.box(cottage, ivory, [-.375, .374, .587], [.31, .036, .084]);

  const duvet = k.mesh(cottage, duvetGeometry(), ivory, [0, 1.03, .015]);
  duvet.name = 'ivory-draped-quilt-roof';
  // The hem and quilt seams lie on the blanket itself, not on a second roof.
  for (let i = 0; i < 3; i++) {
    const z = -.34 + i * .27;
    thread(k, cottage, cream, [[-.71, .995, z], [-.50, 1.091, z - .008],
      [0, 1.132, z], [.50, 1.091, z + .008], [.71, .995, z]], .005);
  }
  for (let i = 0; i < 15; i++) {
    const x = -.67 + i * .094;
    k.box(cottage, threadGold, [x, .969, .592], [.035, .007, .009]);
  }

  // Draped navy front curtains make a small fort/tent entrance. Cream rope
  // piping, two bows and a soft crescent are sewn ornaments, not extra lights.
  const canopy = new THREE.Group(); canopy.name = 'crescent-door-canopy'; cottage.add(canopy);
  k.mesh(canopy, curtainGeometry([[.26, 1.043], [-.052, .87], [-.095, .16],
    [.005, .23], [.075, .676], [.26, .851]]), navy, [0, 0, .594]);
  k.mesh(canopy, curtainGeometry([[.26, 1.043], [.541, .867], [.605, .162],
    [.491, .229], [.441, .676], [.26, .851]]), navy, [0, 0, .594]);
  thread(k, canopy, ivory, [[-.095, .17, .639], [-.047, .39, .649], [.026, .688, .65],
    [.145, .847, .658], [.26, .88, .657], [.392, .784, .65], [.466, .568, .648], [.60, .17, .638]], .021);
  thread(k, canopy, threadGold, [[-.078, .23, .645], [-.047, .65, .646], [.017, .861, .646],
    [.258, 1.032, .644], [.532, .852, .644], [.586, .245, .644]], .006);
  const moon = k.mesh(canopy, crescentGeometry(), gold, [.075, .901, .666]);
  moon.name = 'reference-fortress-gold-crescent'; moon.rotation.z = -.21;
  k.mesh(canopy, starGeometry(.047), gold, [.359, .918, .665]);
  for (const [x, y] of [[-.036, .389], [.514, .387]]) {
    k.ball(canopy, ivory, [x, y, .672], [.028, .022, .022]);
    for (const side of [-1, 1]) {
      const loop = k.mesh(canopy, new THREE.TorusGeometry(.027, .006, 6, 16), ivory,
        [x + side * .026, y + .009, .666], [1.1, .63, 1]); loop.rotation.z = side * .5;
      thread(k, canopy, ivory, [[x, y, .672], [x + side * .013, y - .032, .673],
        [x + side * .023, y - .067, .672]], .007);
    }
  }

  // Three small matte stars echo the reference garland without creating a
  // competing fourth/fifth/sixth status light.
  thread(k, cottage, threadGold, [[-.562, .836, .566], [-.379, .792, .585], [-.184, .837, .565]], .006);
  for (const [x, y] of [[-.523, .783], [-.378, .749], [-.233, .786]]) {
    k.mesh(cottage, starGeometry(.028), threadGold, [x, y, .579]).name = 'reference-matte-star-garland';
  }

  const bedding = k.ball(cottage, ivory, [0, 1.169, -.04], [.327, .038, .264]);
  bedding.name = 'roof-perch-ivory-pillow';
  for (const [index, x, z] of [[0, -.302, .25], [1, .206, .325]]) {
    const pillow = k.box(cottage, index ? blue : navy, [x, 1.188, z], [.335, .149, .245]);
    pillow.rotation.y = -.147 + (index ? .13 : -.13);
    pillow.rotation.z = index ? -.035 : .055;
    pillow.name = `reference-roof-paw-quilt-cushion-${index + 1}`;
    const star = k.mesh(cottage, starGeometry(index ? .036 : .046), gold,
      [x, 1.187, z + .124]); star.rotation.z = index ? .12 : -.12;
  }
  const roofPerch = new THREE.Group(); roofPerch.name = 'roof-perch-cat-footing';
  roofPerch.position.set(...CAT_FOOTING); house.add(roofPerch);

  // A short ladder and scattered soft cushions attach the fort to its fence
  // rather than extending another miniature house outside the map.
  const ladder = new THREE.Group(); ladder.name = 'reference-fortress-side-ladder'; cottage.add(ladder);
  for (const z of [-.16, .11]) thread(k, ladder, timber,
    [[-.716, .11, z + .13], [-.675, .43, z + .065], [-.62, .84, z]], .023);
  for (let i = 0; i < 5; i++) {
    const y = .21 + i * .132, t = (y - .11) / .73;
    thread(k, ladder, timber, [[-.716 + .096 * t, y, -.03 - .13 * t],
      [-.716 + .096 * t, y + .005, .24 - .13 * t]], .02);
  }
  for (const [x, y, z, color] of [[-.60, .19, .325, navy], [-.58, .292, .337, ivory],
    [-.539, .111, -.371, blue]]) {
    const pillow = k.box(cottage, color, [x, y, z], [.27, .14, .245]);
    pillow.rotation.y = -.17; pillow.rotation.z = .09;
    pillow.name = 'reference-fortress-loose-cushion';
  }

  const branch = new THREE.Group(); branch.name = 'reference-roof-lantern-branch'; cottage.add(branch);
  thread(k, branch, timber, [[-.46, 1.075, -.16], [-.49, 1.3, -.16], [-.51, 1.56, -.18]], .041);
  thread(k, branch, timber, [[-.49, 1.46, -.16], [-.60, 1.48, -.06], [-.74, 1.47, .03]], .035);
  thread(k, branch, bark, [[-.48, 1.14, -.124], [-.515, 1.34, -.128], [-.53, 1.48, -.147]], .006);
  k.mesh(branch, new THREE.TorusGeometry(.044, .007, 6, 16), bark, [-.727, 1.412, .038]);
  const lanternLight = k.ball(branch, progressMaterial(), [-.727, 1.275, .04], [.089, .108, .076]);
  lanternLight.name = 'progress-roof-lantern-light';
  k.box(branch, gold, [-.727, 1.371, .04], [.17, .045, .14]);
  k.box(branch, gold, [-.727, 1.174, .04], [.138, .03, .122]);
  for (const side of [-1, 1]) k.box(branch, gold,
    [-.727 + side * .079, 1.272, .04], [.012, .172, .075]);
  k.ball(branch, ivory, [-.727, 1.261, .114], [.039, .029, .009]);
  for (const side of [-1, 1]) {
    const ear = k.box(branch, ivory, [-.727 + side * .028, 1.285, .112], [.023, .034, .012]);
    ear.rotation.z = side * -.4;
    k.ball(branch, dark, [-.727 + side * .014, 1.264, .123], [.005, .007, .003]);
  }

  const lamps = [window, doorLight, lanternLight], texture = glowTexture();
  const contact = new THREE.Mesh(new THREE.PlaneGeometry(1.45, 1.17),
    new THREE.MeshBasicMaterial({ map: texture, color: 0x080d1c,
      transparent: true, opacity: .5, depthWrite: false, toneMapped: false }));
  contact.name = 'reference-fortress-soft-contact-shadow';
  contact.rotation.x = -Math.PI / 2; contact.position.set(0, .006, .025); cottage.add(contact);
  const progressGlows = lamps.map((lamp, index) => {
    const material = new THREE.SpriteMaterial({ map: texture, color: 0xffb936,
      opacity: .44, transparent: true, blending: THREE.AdditiveBlending,
      depthWrite: false, depthTest: true, toneMapped: false });
    const glow = new THREE.Sprite(material); glow.name = `${lamp.name}-soft-halo`;
    glow.position.copy(lamp.position); glow.position.z += index === 2 ? .094 : .044;
    glow.scale.set(...(index === 2 ? [.39, .45, 1] : [.52, .60, 1]));
    glow.visible = false; glow.userData.progressStage = index + 1; lamp.parent.add(glow);
    lamp.userData.progressStage = index + 1;
    lamp.userData.progressPart = ['window', 'door', 'roof-lantern'][index];
    return glow;
  });
  cottage.userData.referenceStyle = 'Navy quilt fortress with roof cat, ivory bedding and three warm lights';
  return { door, window, lamps, roofPerch, progressGlows };
}
