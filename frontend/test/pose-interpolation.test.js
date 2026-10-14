// 포즈 보간의 연속성, 시간 지터, 정지, ±π 회전 처리를 검사.

import assert from 'node:assert/strict';
import test from 'node:test';
import { createPoseInterpolator } from '../src/game/poseInterpolation.js';

const close = (actual, expected, tolerance = 1e-9) =>
  assert.ok(Math.abs(actual - expected) < tolerance, `${actual} != ${expected}`);
const radians = degrees => degrees * Math.PI / 180;

test('5 Hz measurements produce continuous, constant-speed motion at 60 FPS', () => {
  const interpolation = createPoseInterpolator();
  let previous = null;
  for (let frame = 0; frame <= 120; frame++) {
    const time = frame * (1000 / 60);
    if (frame % 12 === 0) interpolation.push([time / 1000, time / 2000, 0], time);
    const pose = interpolation.sample(time);
    close(pose[0], Math.max(0, (time - 200) / 1000));
    close(pose[1], Math.max(0, (time - 200) / 2000));
    if (frame > 12) close(pose[0] - previous[0], 1 / 60);
    previous = pose;
  }
});

test('timestamp jitter uses actual intervals and does not overshoot a delayed packet', () => {
  const interpolation = createPoseInterpolator();
  interpolation.push([0, 0, 0], 0);
  interpolation.push([.18, 0, 0], 180);
  close(interpolation.sample(270)[0], .07);
  close(interpolation.sample(390)[0], .18);
  interpolation.push([.4, 0, 0], 400);
  close(interpolation.sample(400)[0], .2);
  close(interpolation.sample(470)[0], .27);
  interpolation.push([.59, 0, 0], 590);
  close(interpolation.sample(660)[0], .46);
  close(interpolation.sample(700)[0], .5);
});

test('duplicate stationary packets stop at the measured position with no extrapolation', () => {
  const interpolation = createPoseInterpolator();
  interpolation.push([0, 0, 0], 0);
  interpolation.push([.1, 0, .2], 200);
  interpolation.push([.2, 0, .4], 400);
  interpolation.push([.2, 0, .4], 600);
  close(interpolation.sample(500)[0], .15);
  for (const time of [600, 650, 800, 1000, 10000]) {
    close(interpolation.sample(time)[0], .2);
    close(interpolation.sample(time)[2], .4);
  }
});

test('rotation crosses ±π on the short arc and stays numerically continuous', () => {
  const interpolation = createPoseInterpolator();
  interpolation.push([0, 0, radians(179)], 0);
  interpolation.push([0, 0, radians(-179)], 200);
  close(interpolation.sample(300)[2], Math.PI);
  close(interpolation.sample(400)[2], radians(181));
  interpolation.push([0, 0, radians(-177)], 400);
  close(interpolation.sample(500)[2], radians(182));
  close(interpolation.sample(600)[2], radians(183));

  interpolation.clear();
  interpolation.push([0, 0, radians(-179)], 0);
  interpolation.push([0, 0, radians(179)], 200);
  close(interpolation.sample(300)[2], -Math.PI);
  close(interpolation.sample(400)[2], radians(-181));
});

test('initial appearance, explicit reset and teleports snap immediately', () => {
  const interpolation = createPoseInterpolator();
  assert.equal(interpolation.sample(0), null);
  interpolation.push([2, 3, .5], 100);
  assert.deepEqual(interpolation.sample(100), [2, 3, .5]);
  interpolation.push([2.1, 3, .5], 300);
  interpolation.push([0, 0, -1], 400, { snap: true });
  assert.deepEqual(interpolation.sample(400), [0, 0, -1]);
  interpolation.push([.1, 0, -1], 600);
  interpolation.push([2, 1, 1], 700);
  assert.deepEqual(interpolation.sample(700), [2, 1, 1]);
  interpolation.clear();
  assert.equal(interpolation.sample(800), null);
  interpolation.push([7, 8, 9], 900);
  assert.deepEqual(interpolation.sample(900), [7, 8, 9]);
});

test('teleport detection compares raw packets rather than the delayed rendered pose', () => {
  const interpolation = createPoseInterpolator({ snapDistance: 1 });
  interpolation.push([0, 0, 0], 0);
  interpolation.push([.75, 0, 0], 200);
  interpolation.push([1.5, 0, 0], 400);
  close(interpolation.sample(400)[0], .75);
});

test('a stale stream resumes at the new measurement without sweeping through old poses', () => {
  const interpolation = createPoseInterpolator();
  interpolation.push([0, 0, 0], 0);
  interpolation.push([.1, 0, 0], 200);
  close(interpolation.sample(1000)[0], .1);
  interpolation.push([.2, .1, 1], 1000);
  assert.deepEqual(interpolation.sample(1000), [.2, .1, 1]);
  interpolation.push([.3, .1, 1], 1200);
  close(interpolation.sample(1300)[0], .25);
});

test('missing or malformed poses clear history; invalid and old timestamps are ignored', () => {
  const interpolation = createPoseInterpolator();
  for (const pose of [null, undefined, [], [1, 2], new Array(3), [1, 2, NaN], [1, Infinity, 2]]) {
    interpolation.push([1, 2, 3], 100);
    assert.equal(interpolation.push(pose, 200), false);
    assert.equal(interpolation.sample(200), null);
  }
  interpolation.push([1, 2, 3], 100);
  assert.equal(interpolation.push([2, 2, 3], NaN), false);
  assert.equal(interpolation.push([2, 2, 3], 50), false);
  assert.deepEqual(interpolation.sample(400), [1, 2, 3]);
  assert.equal(interpolation.sample(Infinity), null);
});

test('same-timestamp packets replace rather than create a zero-duration interval', () => {
  const interpolation = createPoseInterpolator();
  interpolation.push([0, 0, radians(179)], 0);
  interpolation.push([.1, 0, radians(-179)], 200);
  interpolation.push([.2, 0, radians(-177)], 200);
  close(interpolation.sample(300)[0], .1);
  close(interpolation.sample(300)[2], radians(181));
  assert.ok(interpolation.sample(400).every(Number.isFinite));
});

test('input/output mutations cannot change history and history stays bounded', () => {
  const interpolation = createPoseInterpolator();
  const source = [1, 2, 3];
  interpolation.push(source, 0);
  source[0] = 100;
  const rendered = interpolation.sample(0);
  rendered[0] = 200;
  assert.deepEqual(interpolation.sample(0), [1, 2, 3]);

  interpolation.clear();
  for (let i = 0; i < 10000; i++) interpolation.push([i / 100, 0, 0], i * 200);
  // Sampling before the retained history clamps to sample 9968, not sample 0.
  close(interpolation.sample(0)[0], 99.68);
  close(interpolation.sample(10000 * 200)[0], 99.99);
});

test('revision marks discontinuities so dependent presentation state can snap too', () => {
  const interpolation = createPoseInterpolator();
  assert.equal(interpolation.revision, 0);
  interpolation.push([0, 0, 0], 0);
  assert.equal(interpolation.revision, 1);
  interpolation.push([.1, 0, 0], 200);
  interpolation.sample(300);
  assert.equal(interpolation.revision, 1);
  interpolation.push([2, 0, 0], 400);
  assert.equal(interpolation.revision, 2);
  interpolation.push([2.1, 0, 0], 1200);
  assert.equal(interpolation.revision, 3);
  interpolation.push([2.2, 0, 0], 1300, { snap: true });
  assert.equal(interpolation.revision, 4);
  interpolation.push(null, 1400);
  assert.equal(interpolation.revision, 5);
  interpolation.push([2.3, 0, 0], 1500);
  assert.equal(interpolation.revision, 6);
  interpolation.clear();
  assert.equal(interpolation.revision, 7);
  assert.throws(() => { interpolation.revision = 0; }, TypeError);
});
