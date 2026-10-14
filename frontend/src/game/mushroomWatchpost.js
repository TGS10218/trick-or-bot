import * as THREE from 'three';

// This is a local art skin. The caller owns the house transform, pad and webcam
// anchors. In particular, none of these dimensions are gameplay coordinates.
const CAT_FOOTING = [0, 1.205, -.04];

function thread(k, parent, material, points, radius) {
  const curve = new THREE.CatmullRomCurve3(points.map(point => new THREE.Vector3(...point)));
  return k.mesh(parent, new THREE.TubeGeometry(curve, Math.max(10, points.length * 5), radius, 6, false),
    material, [0, 0, 0]);
}

function archGeometry(width, height, depth) {
  const r = width / 2, shoulder = height - r;
  const outline = new THREE.Shape();
  outline.moveTo(-r, 0);
  outline.lineTo(r, 0);
  outline.lineTo(r, shoulder);
  outline.absarc(0, shoulder, r, 0, Math.PI, false);
  outline.lineTo(-r, 0);
  return new THREE.ExtrudeGeometry(outline, { depth, bevelEnabled: true,
    bevelSize: .017, bevelThickness: .013, bevelSegments: 3, curveSegments: 16, steps: 1 });
}

function mushroomCapGeometry() {
  // A single smooth surface gives the roof a soft, slightly scalloped outline
  // without the intersecting balls that make a roof look like separate props.
  const geometry = new THREE.SphereGeometry(1, 40, 20);
  const position = geometry.attributes.position;
  for (let i = 0; i < position.count; i++) {
    const x = position.getX(i), y = position.getY(i), z = position.getZ(i);
    const angle = Math.atan2(z, x);
    const lobe = 1 + .035 * Math.sin(angle * 7 + .4) * (1 - y * y);
    const lift = .012 * Math.sin(angle * 5) * (1 - y * y);
    position.setXYZ(i, x * .79 * lobe, y * (y < 0 ? .10 : .245) + lift, z * .64 * lobe);
  }
  geometry.computeVertexNormals();
  return geometry;
}

function progressGlowTexture() {
  const size = 64, pixels = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const radius = Math.hypot((x + .5 - size / 2) / (size / 2),
      (y + .5 - size / 2) / (size / 2));
    const alpha = Math.max(0, 1 - radius) ** 2.25;
    pixels.set([255, 255, 255, Math.round(alpha * 255)], (y * size + x) * 4);
  }
  const texture = new THREE.DataTexture(pixels, size, size);
  texture.needsUpdate = true;
  return texture;
}

/** Reference-led felt cottage, exclusively used by the level 4 left watchpost. */
export function createMushroomWatchpostHouse({ k, house }) {
  const cottage = new THREE.Group();
  cottage.name = 'reference-mushroom-watchpost-cottage';
  house.add(cottage);
  const cream = k.material(0xf0dca8), ivory = k.material(0xffecc2);
  const berry = k.material(0xbc1751);
  const green = k.material(0x667c2f), leafGreen = k.material(0x728b32);
  const leafLight = k.material(0x9aa143), vine = k.material(0x435d26);
  const timber = k.material(0x885d32), barkShade = k.material(0x654524);
  const brass = k.material(0xc89b41), dark = k.material(0x302634);
  const progressMaterial = () => k.material(0x493d28, {
    emissive: 0xffc747, emissiveIntensity: 0, roughness: .7,
  }).clone();

  // A broad, gently rounded stem leaves room for the three distinct facade
  // features in the reference: left window, hanging sign and right-hand door.
  const stem = k.cylinder(cottage, cream, [0, .475, .045], .605, .83);
  stem.scale.z = .49;
  stem.name = 'reference-cottage-broad-cream-stem';
  k.ball(cottage, cream, [0, .13, .045], [.604, .13, .49]);
  k.ball(cottage, ivory, [0, .82, .045], [.616, .10, .503]);

  const door = k.mesh(cottage, archGeometry(.345, .69, .037), green, [.255, .074, .522]);
  door.name = 'treat-door-facing-local-positive-z';
  door.userData.thresholdLocal = [.255, .074, .585];
  for (let i = -1; i <= 1; i++) {
    k.box(cottage, vine, [.255 + i * .075, .267, .57], [.009, .33, .007]);
  }
  const doorLight = k.ball(cottage, progressMaterial(), [.255, .51, .579], [.108, .147, .02]);
  doorLight.name = 'progress-door-light';
  const doorRim = k.mesh(cottage, new THREE.TorusGeometry(1, .105, 8, 32), leafLight,
    [.255, .51, .582], [.119, .158, .036]);
  doorRim.name = 'reference-door-oval-window-frame';
  k.box(cottage, green, [.255, .51, .605], [.019, .272, .018]);
  k.box(cottage, green, [.255, .51, .605], [.20, .019, .018]);
  k.ball(cottage, brass, [.381, .302, .594], [.026, .028, .024]);
  k.box(cottage, ivory, [.255, .06, .625], [.43, .075, .23]).name = 'reference-cottage-doorstep';

  const window = k.ball(cottage, progressMaterial(), [-.402, .558, .43], [.12, .151, .025]);
  window.name = 'progress-window-light';
  // The window is set on the curved front-left wall, turning very slightly
  // toward the front so the mullions still read at the fixed game camera.
  const windowFrame = k.mesh(cottage, new THREE.TorusGeometry(1, .105, 8, 32), leafLight,
    [-.402, .558, .444], [.13, .162, .037]);
  windowFrame.name = 'reference-round-cottage-window-frame';
  k.box(cottage, green, [-.402, .558, .473], [.018, .285, .021]);
  k.box(cottage, green, [-.402, .558, .473], [.232, .018, .021]);
  k.box(cottage, ivory, [-.40, .388, .451], [.29, .037, .085]);

  // Candy sign is decoration, never a fourth progress light.
  const sign = new THREE.Group(); sign.name = 'reference-hanging-candy-sign';
  sign.position.set(-.086, .473, .555); sign.rotation.z = -.055; cottage.add(sign);
  k.box(sign, timber, [0, 0, 0], [.222, .21, .035]);
  k.box(sign, barkShade, [0, .094, .023], [.247, .035, .042]);
  for (const side of [-1, 1]) k.box(sign, barkShade, [side * .072, .136, -.015], [.014, .093, .018]);
  k.ball(sign, ivory, [0, -.005, .032], [.049, .038, .013]);
  for (const side of [-1, 1]) {
    const wrap = k.box(sign, ivory, [side * .061, -.005, .032], [.044, .053, .015]);
    wrap.rotation.z = side * .54;
  }

  const cap = k.mesh(cottage, mushroomCapGeometry(), berry, [0, .958, .04]);
  cap.name = 'reference-scalloped-raspberry-mushroom-cap';
  // Cream gills at the lip visually join the broad roof and the soft stem.
  const rim = k.ball(cottage, ivory, [0, .907, .04], [.77, .072, .625]);
  rim.name = 'reference-cream-mushroom-roof-lip';
  for (let i = 0; i < 14; i++) {
    const a = i * Math.PI * 2 / 14;
    const seam = k.ball(cottage, cream,
      [Math.sin(a) * .645, .886, .04 + Math.cos(a) * .516], [.017, .024, .077]);
    seam.rotation.y = a;
  }
  const roofSpots = [
    [-.56, .25, .102], [-.20, .53, .071], [.37, .45, .105], [.63, .08, .069],
    [.45, -.30, .073], [-.48, -.31, .083], [.04, -.49, .088], [-.69, -.045, .05],
  ];
  for (const [x, z, radius] of roofSpots) {
    const rise = Math.sqrt(Math.max(.015, 1 - (x / .79) ** 2 - (z / .64) ** 2));
    const dot = k.ball(cottage, ivory, [x, .959 + .245 * rise, z + .04], [radius, .012, radius * .79]);
    dot.name = 'reference-cap-ivory-spot';
    dot.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0),
      new THREE.Vector3(x / (.79 ** 2), rise / .245, z / (.64 ** 2)).normalize());
  }

  const moss = new THREE.Group(); moss.name = 'reference-roof-moss-cat-bedding'; cottage.add(moss);
  for (let i = 0; i < 9; i++) {
    const a = i * Math.PI * 2 / 9;
    const cushion = k.ball(moss, i % 3 ? leafGreen : leafLight,
      [Math.sin(a) * .273, 1.153 + (i % 2) * .007, -.04 + Math.cos(a) * .227], [.156, .052, .111]);
    cushion.rotation.y = -a;
  }
  const bedding = k.ball(moss, leafGreen, CAT_FOOTING.map((v, i) => i === 1 ? v - .036 : v), [.31, .038, .25]);
  bedding.name = 'roof-perch-soft-moss';
  // Raised leaves follow the existing cat's two front paws. Their bases merge
  // into the cap while the tops support the paws; the webcam/cat anchor stays put.
  for (const [index, x, z] of [[0, -.302, .250], [1, .206, .325]]) {
    const pawCushion = k.ball(moss, index ? leafGreen : leafLight,
      [x, 1.189, z], [.18, .081, .14]);
    pawCushion.rotation.y = -.147 + (index ? .13 : -.13);
    pawCushion.name = `reference-roof-front-paw-leaf-${index + 1}`;
  }
  const roofPerch = new THREE.Group(); roofPerch.name = 'roof-perch-cat-footing';
  roofPerch.position.set(...CAT_FOOTING); house.add(roofPerch);

  // An irregular branch and one warm hanging lantern replace the old row of
  // roof bulbs. It sits beside, rather than through, the perched cat silhouette.
  const branch = new THREE.Group(); branch.name = 'reference-roof-lantern-branch'; cottage.add(branch);
  thread(k, branch, timber, [[-.46, 1.075, -.16], [-.49, 1.3, -.16], [-.51, 1.56, -.18]], .041);
  thread(k, branch, timber, [[-.49, 1.46, -.16], [-.60, 1.48, -.06], [-.74, 1.47, .03]], .035);
  thread(k, branch, barkShade, [[-.48, 1.14, -.124], [-.515, 1.34, -.128], [-.53, 1.48, -.147]], .006);
  k.ball(branch, brass, [-.726, 1.458, .034], [.037, .028, .028]);
  const hanger = k.mesh(branch, new THREE.TorusGeometry(.044, .007, 6, 16), barkShade,
    [-.727, 1.412, .038]);
  hanger.name = 'reference-lantern-hanging-loop';
  const lanternLight = k.ball(branch, progressMaterial(), [-.727, 1.275, .04], [.089, .108, .076]);
  lanternLight.name = 'progress-roof-lantern-light';
  k.box(branch, brass, [-.727, 1.371, .04], [.17, .045, .14]);
  k.box(branch, brass, [-.727, 1.174, .04], [.138, .03, .122]);
  for (const side of [-1, 1]) k.box(branch, brass,
    [-.727 + side * .079, 1.272, .04], [.012, .172, .075]);
  // An opaque cream cat emblem is visible against the glowing lantern glass.
  k.ball(branch, ivory, [-.727, 1.261, .114], [.039, .029, .009]);
  for (const side of [-1, 1]) {
    const ear = k.box(branch, ivory, [-.727 + side * .028, 1.285, .112], [.023, .034, .012]);
    ear.rotation.z = side * -.40;
    k.ball(branch, dark, [-.727 + side * .014, 1.264, .123], [.005, .007, .003]);
  }

  function littleMushroom(position, scale, capMaterial = berry) {
    const sprout = new THREE.Group(); sprout.position.set(...position); sprout.scale.setScalar(scale);
    sprout.name = 'reference-small-garden-mushroom'; cottage.add(sprout);
    k.cylinder(sprout, ivory, [0, .12, 0], .049, .23);
    k.ball(sprout, capMaterial, [0, .265, 0], [.135, .085, .12]);
    k.ball(sprout, cream, [0, .238, 0], [.13, .019, .118]);
    for (const [x, z] of [[-.055, .045], [.052, .03], [.015, -.05]]) {
      k.ball(sprout, ivory, [x, .33, z], [.024, .009, .018]);
    }
    for (const side of [-1, 1]) k.ball(sprout, dark, [side * .019, .141, .047], [.006, .011, .006]);
  }
  littleMushroom([-.46, 1.055, .25], .68);
  littleMushroom([.43, 1.06, -.20], .57);
  littleMushroom([-.54, .13, .31], .75, cream);
  littleMushroom([-.28, .065, .55], .53);
  littleMushroom([.52, .11, .23], .77);

  // Low moss and side ivy fill the joints without hiding the door or window.
  for (let i = 0; i < 11; i++) {
    const a = -.9 + i * .42;
    const x = Math.sin(a) * .565, z = Math.cos(a) * .45 + .04;
    if (z > .35 && x > .03) continue; // Leave the doorstep open.
    const tuft = k.ball(cottage, i % 3 ? leafGreen : leafLight, [x, .075, z], [.11, .075, .08]);
    tuft.rotation.y = a;
  }
  for (const side of [-1, 1]) {
    thread(k, cottage, vine, [[side * .535, .1, .23], [side * .571, .34, .18],
      [side * .533, .57, .255], [side * .531, .83, .19]], .015);
    for (let i = 0; i < 5; i++) {
      const leaf = k.ball(cottage, i % 2 ? leafGreen : leafLight,
        [side * (.535 + (i % 2) * .035), .18 + i * .129, .255 - (i % 2) * .03], [.055, .047, .024]);
      leaf.rotation.z = side * (i % 2 ? -.55 : .55);
    }
  }
  // A stitched line under the cap suggests a sewn felt skin, not stonework.
  const stitch = k.material(0xe7bea0);
  for (let i = 0; i < 9; i++) {
    const a = -.95 + i * .24;
    k.box(cottage, stitch, [Math.sin(a) * .588, .789, .045 + Math.cos(a) * .48], [.017, .025, .012]);
  }
  const lamps = [window, doorLight, lanternLight];
  const glowTexture = progressGlowTexture();
  // A local contact shadow grounds the plush stem without another scene light
  // or a shadow map. It remains within the cottage's decorative footprint.
  const contact = new THREE.Mesh(new THREE.PlaneGeometry(1.42, 1.16),
    new THREE.MeshBasicMaterial({ map: glowTexture, color: 0x071309,
      transparent: true, opacity: .5, depthWrite: false, toneMapped: false }));
  contact.name = 'reference-cottage-soft-contact-shadow';
  contact.rotation.x = -Math.PI / 2; contact.position.set(0, .006, .045);
  cottage.add(contact);
  // These tiny camera-facing haloes belong to the same three stage indicators.
  // They add no scene lights, never brighten gameplay, and start hidden.
  const progressGlows = lamps.map((lamp, index) => {
    const material = new THREE.SpriteMaterial({ map: glowTexture, color: 0xffb936,
      opacity: .44, transparent: true, blending: THREE.AdditiveBlending,
      depthWrite: false, depthTest: true, toneMapped: false });
    const glow = new THREE.Sprite(material);
    glow.name = `${lamp.name}-soft-halo`;
    glow.position.copy(lamp.position);
    glow.position.z += index === 2 ? .094 : .044;
    glow.scale.set(...(index === 2 ? [.39, .45, 1] : [.52, .60, 1]));
    glow.visible = false;
    glow.userData.progressStage = index + 1;
    lamp.parent.add(glow);
    return glow;
  });
  for (let i = 0; i < lamps.length; i++) {
    lamps[i].userData.progressStage = i + 1;
    lamps[i].userData.progressPart = ['window', 'door', 'roof-lantern'][i];
  }
  cottage.userData.referenceStyle = 'Three Lights at Mushroom Cottage';
  return { door, window, lamps, roofPerch, progressGlows };
}
