// 목적: 화면에 그려지는 캐릭터가 끊기지 않게 움직이도록 하는 것.
// 5 Hz 로 오는 포즈를 60 FPS 로 부드럽게 보간한다. 정지하면 외삽하지 않는다.

const MAX_SAMPLES = 32;
const STALE_GAP_MS = 650;
const TWO_PI = 2 * Math.PI;

function shortestAngle(angle) {
  return ((angle + Math.PI) % TWO_PI + TWO_PI) % TWO_PI - Math.PI;
}

/**
 * Presentation-only pose history. Rendering one packet behind the 5 Hz pose
 * stream lets every frame interpolate measured positions without predicting
 * movement beyond the most recent server pose.
 */
export function createPoseInterpolator({ delayMs = 200, snapDistance = 1 } = {}) {
  if (!Number.isFinite(delayMs) || delayMs < 0) {
    throw new RangeError('Pose interpolation delay must be finite and non-negative');
  }
  if (!Number.isFinite(snapDistance) || snapDistance < 0) {
    throw new RangeError('Pose snap distance must be finite and non-negative');
  }

  const samples = [];
  let revision = 0;

  function clear() {
    samples.length = 0;
    revision++;
  }

  function push(pose, nowMs, { snap = false } = {}) {
    if (!Array.isArray(pose) || ![pose[0], pose[1], pose[2]].every(Number.isFinite)) {
      clear();
      return false;
    }
    if (!Number.isFinite(nowMs)) return false;

    const previous = samples.at(-1);
    if (previous && nowMs < previous.time && !snap) return false;
    const discontinuity = previous && (
      nowMs - previous.time > STALE_GAP_MS ||
      Math.hypot(pose[0] - previous.pose[0], pose[1] - previous.pose[1]) > snapDistance
    );
    if (!previous || snap || discontinuity) clear();

    // Replace packets received in the same clock tick; never divide by zero.
    if (samples.at(-1)?.time === nowMs) samples.pop();
    const last = samples.at(-1);
    const copiedPose = pose.slice(0, 3);
    if (last) copiedPose[2] = last.pose[2] + shortestAngle(pose[2] - last.pose[2]);
    samples.push({ time: nowMs, pose: copiedPose });
    if (samples.length > MAX_SAMPLES) samples.shift();
    return true;
  }

  function sample(nowMs) {
    if (!samples.length || !Number.isFinite(nowMs)) return null;
    const time = nowMs - delayMs;
    if (time <= samples[0].time) return samples[0].pose.slice();
    for (let i = 1; i < samples.length; i++) {
      const next = samples[i];
      if (time > next.time) continue;
      const previous = samples[i - 1];
      const alpha = (time - previous.time) / (next.time - previous.time);
      return previous.pose.map((value, axis) => value + (next.pose[axis] - value) * alpha);
    }
    // Dropouts and stops hold the latest measurement rather than drifting.
    return samples.at(-1).pose.slice();
  }

  return { push, sample, clear, get revision() { return revision; } };
}
