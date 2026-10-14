import { MathUtils, Quaternion } from 'three';

// Result-only pose layered on FAILED; gameplay clips and the GLB stay unchanged.
export function createPumpkinCry(gltf, controller) {
  const get = (name) => gltf.scene.getObjectByName(name);
  const hat = get('Hat_follow');
  const arms = [get('Candy_arm'), get('Free_arm')];
  const wrist = get('Candy_wrist');
  const brows = [get('Left_brow'), get('Right_brow')];
  const tears = [get('Tear_Left'), get('Tear_Right')];
  const clip = gltf.animations.find((item) => item.name === 'FAILED');
  const tracks = new Map(clip.tracks.map((track) => [track.name, track.createInterpolant()]));
  const armRotations = [...arms, wrist].map((node) =>
    new Quaternion().fromArray(tracks.get(`${node.name}.quaternion`).evaluate(0)));

  return (time) => {
    const t = time % clip.duration;
    controller.mixer.setTime(t);
    // Constant mixer tracks may skip writes. Restore before adding offsets so
    // the hat and arms never accumulate movement across frames.
    for (const node of [hat, ...arms, wrist]) {
      node.position.fromArray(tracks.get(`${node.name}.position`).evaluate(t));
      node.quaternion.fromArray(tracks.get(`${node.name}.quaternion`).evaluate(t));
    }
    const sob = (1 - Math.cos(time * Math.PI * 2 / 1.4)) / 2;
    for (const brow of brows) {
      brow.morphTargetInfluences[brow.morphTargetDictionary.SOB] = .6 + .4 * sob;
      brow.position.y = .022 * sob;
    }
    const lift = (1 - Math.cos(time * Math.PI * 2 / .7)) / 2;
    [...arms, wrist].forEach((node, i) => node.quaternion.copy(armRotations[i]));
    arms[0].position.y += .16 * lift;
    arms[1].position.y += .18 * lift;

    const slip = MathUtils.smoothstep(time, .45, 2.6);
    const settle = time > 2.6 ? .025 * Math.exp(-(time - 2.6) * 4) * Math.sin((time - 2.6) * 11) : 0;
    hat.position.x += 1.12 * slip;
    hat.position.y -= .34 * slip + settle;
    hat.position.z += .38 * slip;
    hat.rotation.z -= .52 * slip;
    hat.rotation.x += .025 * slip;
    tears.forEach((tear, i) => {
      const p = ((time + i * .46) % 1.05) / 1.05;
      const size = Math.min(1, p / .12, (1 - p) / .14) * .82;
      tear.position.y = 1.51 - .67 * p * p;
      tear.position.z = 1.15;
      tear.scale.set(size, size * (1 + .15 * p), size);
    });
  };
}
