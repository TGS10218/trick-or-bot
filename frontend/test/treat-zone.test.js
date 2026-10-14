// 트릿존 단계별 소리와 완료 한 번, 재접속·재시작 때 지난 소리가 반복되지 않는지 검사.

import assert from 'node:assert/strict';
import test from 'node:test';
import { createTreatEventTracker } from '../src/game/treatZone.js';
const snapshot = (stage, extra = {}) => ({ round: 'a', status: 'authoritative',
  treat: [{ id: 't1', stage, completed: stage === 3 }], ...extra });

test('server stages trigger the existing voice sequence and exactly one completion', () => {
  const tracker = createTreatEventTracker();
  assert.deepEqual(tracker.update(snapshot(0)), []);
  const events = [1, 2, 3].flatMap(stage => tracker.update(snapshot(stage)));
  assert.deepEqual(events.map(event => event.voice), [1, 1, 2]);
  assert.deepEqual(events.map(event => event.completed), [false, false, true]);
  for (let i = 0; i < 5; i++) assert.deepEqual(tracker.update(snapshot(3)), []);
});
test('reconnect and initial completed snapshots do not replay historical fanfares', () => {
  const tracker = createTreatEventTracker();
  assert.deepEqual(tracker.update(snapshot(3)), []);
  tracker.reset();
  assert.deepEqual(tracker.update(snapshot(3, { initial: true })), []);
  assert.deepEqual(tracker.update(snapshot(3)), []);
});
test('round restart clears edges while old or repeated stages cannot replay them', () => {
  const tracker = createTreatEventTracker();
  tracker.update(snapshot(0)); tracker.update(snapshot(3));
  assert.deepEqual(tracker.update(snapshot(1)), []);
  assert.deepEqual(tracker.update(snapshot(3)), []);
  assert.deepEqual(tracker.update(snapshot(0, { round: 'b' })), []);
  assert.equal(tracker.update(snapshot(3, { round: 'b' }))[0].completed, true);
});
test('a skipped stage emits one voice rather than overlapping historical audio', () => {
  const tracker = createTreatEventTracker(); tracker.update(snapshot(0));
  assert.equal(tracker.update(snapshot(3)).length, 1);
});
test('unlinked ROS states cannot fabricate a completed interaction', () => {
  const tracker = createTreatEventTracker(); tracker.update(snapshot(0));
  assert.deepEqual(tracker.update(snapshot(3, { status: 'unlinked' })), []);
});
