// 펌킨 이벤트 묶음을 한 번씩만 재생하고 재접속·숨김·정지 상태를 올바르게 복원하는지 검사.

import assert from 'node:assert/strict';
import test from 'node:test';
import { AnimationClip, Group } from 'three';
import { PumpkinAnimationController, PUMPKIN_EVENT } from '../src/game/PumpkinAnimationController.js';
import { createPumpkinPlayback } from '../src/game/pumpkinPlayback.js';

const CLIPS = ['IDLE', 'WALK', 'ITEM_COLLECTED', 'CANDY_COLLECTED', 'HIT', 'CLEARED', 'FAILED'];
const event = (id, type) => ({ id, type });
const sample = (events = [], extra = {}) => ({ generation: 1, moving: false, events, ...extra });
const game = (s = 'run', round = 'round-1') => ({ s, round });

function fixture(t, { attach = true } = {}) {
  const animation = new PumpkinAnimationController({
    scene: new Group(), animations: CLIPS.map(name => new AnimationClip(name, 1, [])),
  });
  t.after(() => animation.dispose());
  const calls = [];
  for (const method of ['handleEvent', 'playItemCollected', 'reset']) {
    const original = animation[method].bind(animation);
    animation[method] = (...args) => { calls.push([method, ...args]); return original(...args); };
  }
  const playback = createPumpkinPlayback();
  playback.setState(sample(), game());
  if (attach) playback.attach(animation);
  return { animation, playback, calls };
}

test('Pumpkin playback dispatches an ordered event batch once, preserving HIT priority across later pickups', t => {
  const { animation, playback, calls } = fixture(t);
  const events = [event(1, 'ITEM_COLLECTED'), event(2, 'CANDY_COLLECTED'), event(3, 'HIT'), event(4, 'ITEM_COLLECTED')];
  playback.setState(sample(events), game());
  assert.deepEqual(calls, [
    ['playItemCollected'], ['handleEvent', PUMPKIN_EVENT.CANDY_COLLECTED],
    ['handleEvent', PUMPKIN_EVENT.HIT], ['playItemCollected'],
  ]);
  assert.equal(animation.currentClip, 'HIT', 'the controller rejects the later pickup while hurt');
  playback.update(0.25);
  const hitTime = animation.actions.get('HIT').time;
  playback.setState(sample(events), game());
  assert.equal(calls.length, 4);
  assert.equal(animation.actions.get('HIT').time, hitTime, 'repeated snapshots do not restart the action');
  playback.setState(sample([...events, event(5, 'HIT')]), game());
  assert.equal(calls.length, 5);
  assert.equal(animation.actions.get('HIT').time, 0, 'a new hit is a distinct event');
});

test('first mounting a populated snapshot skips old one-shots and restores the current movement loop', t => {
  const animation = new PumpkinAnimationController({
    scene: new Group(), animations: CLIPS.map(name => new AnimationClip(name, 1, [])),
  });
  t.after(() => animation.dispose());
  const playback = createPumpkinPlayback();
  playback.attach(animation);
  playback.setState(sample([event(10, 'HIT')], { moving: true }), game());
  assert.equal(animation.currentClip, 'WALK');
  playback.setState(sample([event(10, 'HIT'), event(11, 'CANDY_COLLECTED')], { moving: true }), game());
  assert.equal(animation.currentClip, 'CANDY_COLLECTED');
});

test('events received before model loading are consumed without replay; attaching restores the latest loop or result', t => {
  const { animation, playback, calls } = fixture(t, { attach: false });
  const events = [event(1, 'ITEM_COLLECTED'), event(2, 'HIT')];
  playback.setState(sample(events, { moving: true }), game());
  playback.attach(animation);
  assert.equal(animation.currentClip, 'WALK');
  assert.deepEqual(calls, []);
  playback.setState(sample(events, { moving: true }), game());
  assert.deepEqual(calls, []);
  playback.attach(null);
  playback.setState(sample([...events, event(3, 'HIT')]), game('clear'));
  playback.attach(animation);
  assert.equal(animation.currentClip, 'CLEARED');
  assert.deepEqual(calls, [['handleEvent', PUMPKIN_EVENT.CLEARED]]);
});

test('hidden and frozen snapshots consume one-shots without a backlog after returning to the map', t => {
  const { animation, playback, calls } = fixture(t);
  playback.setState(sample([event(1, 'ITEM_COLLECTED')]), game(), { visible: false });
  playback.setState(sample([event(1, 'ITEM_COLLECTED'), event(2, 'CANDY_COLLECTED')]), game(), { frozen: true });
  playback.update(5);
  assert.equal(animation.actions.get('IDLE').time, 0);
  playback.setState(sample([event(1, 'ITEM_COLLECTED'), event(2, 'CANDY_COLLECTED')], { moving: true }), game());
  assert.deepEqual(calls, []);
  assert.equal(animation.currentClip, 'WALK');
  playback.setState(sample([event(3, 'HIT')]), game());
  assert.equal(animation.currentClip, 'HIT', 'fresh events still play after returning');
});

test('a frozen active one-shot resumes without a time jump', t => {
  const { animation, playback } = fixture(t);
  const value = sample([event(1, 'HIT')]);
  playback.setState(value, game());
  playback.update(0.25);
  const before = animation.actions.get('HIT').time;
  playback.setState(value, game('paused'), { frozen: true });
  playback.update(20);
  assert.equal(animation.actions.get('HIT').time, before);
  playback.setState(value, game());
  playback.update(0.25);
  assert.equal(animation.actions.get('HIT').time, before + 0.25);
});

test('result state remains locked through same-round reconnect generations and resets only for a real new round', t => {
  const { animation, playback, calls } = fixture(t);
  playback.setState(sample(), game('clear'));
  playback.setState(sample([event(1, 'HIT')], { generation: 2, moving: true }), game('run'));
  assert.equal(animation.currentClip, 'CLEARED');
  playback.setState(sample([], { generation: 3 }), game('over'));
  assert.equal(animation.currentClip, 'CLEARED', 'a contradictory same-round result cannot replace the first result');
  assert.equal(calls.filter(([name]) => name === 'reset').length, 0);
  playback.setState(sample([], { generation: 4, moving: true }), game('run', 'round-2'));
  assert.equal(animation.currentClip, 'WALK');
  assert.equal(animation.terminalState, null);
  assert.equal(calls.filter(([name]) => name === 'reset').length, 1);
});

test('new-round cds/deltas received before st survive the reset, while prior-round events do not replay', t => {
  const { animation, playback, calls } = fixture(t);
  playback.setState(sample([event(1, 'HIT')]), game());
  playback.setState(sample([event(1, 'HIT')]), game('over'));
  const fresh = sample([event(2, 'CANDY_COLLECTED')], { generation: 2 });
  playback.setState(sample([], { generation: 2 }), game('over'));
  playback.setState(fresh, game('over'));
  assert.equal(animation.currentClip, 'FAILED', 'the new delta cannot override the old locked result yet');
  calls.length = 0;
  playback.setState(fresh, game('run', 'round-2'));
  assert.equal(animation.currentClip, 'CANDY_COLLECTED');
  assert.deepEqual(calls, [['reset'], ['handleEvent', PUMPKIN_EVENT.CANDY_COLLECTED]]);
  playback.setState(fresh, game('run', 'round-2'));
  assert.equal(calls.length, 2, 'the recovered event is consumed once in the new round');
});

test('a round change without new event generation clears the result without replaying old history', t => {
  const { animation, playback, calls } = fixture(t);
  const value = sample([event(1, 'HIT')]);
  playback.setState(value, game());
  playback.setState(value, game('over'));
  calls.length = 0;
  playback.setState(value, game('run', 'round-2'));
  assert.equal(animation.currentClip, 'IDLE');
  assert.deepEqual(calls, [['reset']]);
});

test('Pumpkin display-only movement expiry changes WALK to IDLE without a new engine snapshot', t => {
  t.mock.method(performance, 'now', () => 100);
  const { animation, playback } = fixture(t);
  playback.setState(sample([], { moving: true, movingUntil: 650 }), game(), { now: 100 });
  assert.equal(animation.currentClip, 'WALK');
  playback.update(0.1, 650);
  assert.equal(animation.currentClip, 'WALK');
  playback.update(0.1, 651);
  assert.equal(animation.currentClip, 'IDLE');
});

test('new-round events deliberately skipped while hidden, frozen, or loading stay skipped when st arrives', t => {
  for (const state of ['hidden', 'frozen', 'loading']) {
    const { animation, playback, calls } = fixture(t, { attach: state !== 'loading' });
    const fresh = sample([event(1, 'CANDY_COLLECTED')], { generation: 2 });
    const options = state === 'hidden' ? { visible: false } : state === 'frozen' ? { frozen: true } : {};
    playback.setState(sample([], { generation: 2 }), game(), options);
    playback.setState(fresh, game(), options);
    if (state === 'loading') playback.attach(animation);
    calls.length = 0;
    playback.setState(fresh, game('run', 'round-2'));
    assert.equal(animation.currentClip, 'IDLE', `${state} pickup must not become a backlog at the round transition`);
    assert.deepEqual(calls, [['reset']], `${state} pickup must remain consumed`);
  }
});
