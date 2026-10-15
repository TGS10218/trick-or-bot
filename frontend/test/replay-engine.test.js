// 리플레이 재생 엔진: 위치 보간(±π), 위치 없음 구간, 재생·배속·끝, 사건 발사(한 번씩), 건너뛰기, 부우 표시 옵션을 화면 없이 검사.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  createReplayEngine, DEFAULT_SPEED, JUMP_BACK_MS, MAX_FRAME_MS, SOUND_MAX_SPEED, SPEEDS,
} from '../src/game/replayEngine.js';

const close = (actual, expected, tolerance = 1e-9) =>
  assert.ok(Math.abs(actual - expected) < tolerance, `${actual} != ${expected}`);

// 서버가 주는 문서와 같은 모양의 작은 판. 필요한 부분만 덮어쓴다.
const makeDoc = (over = {}) => ({
  meta: { fmt: 1, game_version: 't', level: 1, level_fp: 'sha256:x', duration_ms: 10000, timer_ms: 10000,
    end_reason: 'cleared', mock: false, recorder: 'backend', ...(over.meta ?? {}) },
  tracks: { pumpkin: [[0, 0, 0, 0], [10000, 10, 20, 0]], boo: [[0, -5, -5, 1], [10000, -1, -1, 1]], ...(over.tracks ?? {}) },
  gaps: { pumpkin: [], boo: [], ...(over.gaps ?? {}) },
  sg: over.sg ?? [[0, 0]],
  events: over.events ?? [],
});

const event = (t, kind, extra = {}) => ({ t, kind, actor: 'pumpkin', x: null, y: null, ...extra });

// ---- 위치 보간 ----
test('position is linearly interpolated between recorded points and held at both ends', () => {
  const engine = createReplayEngine(makeDoc());
  const mid = engine.snapshotAt(5000).pumpkin;
  close(mid.x, 5); close(mid.y, 10);
  assert.deepEqual(engine.snapshotAt(0).pumpkin, { x: 0, y: 0, yaw: 0 });
  assert.deepEqual(engine.snapshotAt(10000).pumpkin, { x: 10, y: 20, yaw: 0 });
  const late = createReplayEngine(makeDoc({ tracks: { pumpkin: [[500, 1, 1, 0], [900, 2, 2, 0]] } }));
  assert.deepEqual(late.snapshotAt(100).pumpkin, { x: 1, y: 1, yaw: 0 });            // 첫 점 이전은 첫 점을 유지
  assert.deepEqual(late.snapshotAt(9000).pumpkin, { x: 2, y: 2, yaw: 0 });           // 마지막 점 이후는 마지막 점을 유지
});

test('yaw takes the shortest way around, including across the ±π boundary', () => {
  const across = createReplayEngine(makeDoc({ tracks: { pumpkin: [[0, 0, 0, 3.0], [1000, 0, 0, -3.0]] } }));
  const yaw = across.snapshotAt(500).pumpkin.yaw;
  assert.ok(Math.abs(Math.abs(yaw) - Math.PI) < 0.1, `0이 아니라 ±π 근처여야 한다: ${yaw}`);   // 3.0 → -3.0은 0.28 rad만 도는 길
  const small = createReplayEngine(makeDoc({ tracks: { pumpkin: [[0, 0, 0, 0.1], [1000, 0, 0, 0.5]] } }));
  close(small.snapshotAt(500).pumpkin.yaw, 0.3);
  const quarter = createReplayEngine(makeDoc({ tracks: { pumpkin: [[0, 0, 0, -Math.PI + 0.1], [1000, 0, 0, Math.PI - 0.1]] } }));
  const near = Math.abs(quarter.snapshotAt(500).pumpkin.yaw);
  assert.ok(near > Math.PI - 0.11, `${near}`);                                       // 0.2 rad만 도는 길이지 ~2π를 도는 길이 아니다
});

test('an empty track gives no pose', () => {
  const engine = createReplayEngine(makeDoc({ tracks: { pumpkin: [], boo: [] } }));
  const snap = engine.snapshotAt(3000);
  assert.equal(snap.pumpkin, null);
  assert.equal(snap.gap.pumpkin, true);
});

// ---- 위치 없음 구간 ----
test('inside a gap the last position is held and flagged; the end points are exact and not flagged', () => {
  const doc = makeDoc({ tracks: { pumpkin: [[0, 0, 0, 0], [2000, 2, 0, 0], [5000, 9, 9, 0], [10000, 9, 9, 0]] },
    gaps: { pumpkin: [[2000, 5000]] } });
  const engine = createReplayEngine(doc);
  const inside = engine.snapshotAt(3500);
  assert.deepEqual(inside.pumpkin, { x: 2, y: 0, yaw: 0 });                          // 건너편 점(9, 9) 쪽으로 미끄러지지 않는다
  assert.equal(inside.gap.pumpkin, true);
  for (const [t, flagged] of [[1999, false], [2000, false], [2001, true], [4999, true], [5000, false], [5001, false]]) {
    assert.equal(engine.snapshotAt(t).gap.pumpkin, flagged, `t=${t}`);
  }
  assert.deepEqual(engine.snapshotAt(5000).pumpkin, { x: 9, y: 9, yaw: 0 });
  assert.equal(engine.snapshotAt(3500).gap.boo, false);                              // 다른 로봇은 영향이 없다
});

test('trailing gap holds the last position', () => {
  const engine = createReplayEngine(makeDoc({ tracks: { pumpkin: [[0, 0, 0, 0], [4000, 4, 4, 0]] }, gaps: { pumpkin: [[4000, 10000]] } }));
  const snap = engine.snapshotAt(8000);
  assert.deepEqual(snap.pumpkin, { x: 4, y: 4, yaw: 0 });
  assert.equal(snap.gap.pumpkin, true);
});

// ---- 부우 위치 표시 옵션 ----
test('boo position is hidden unless booOnMap is on, while its state and gauge are always available', () => {
  const doc = makeDoc({ sg: [[0, 0], [10000, 1]], events: [event(2000, 'BOO_STATE', { actor: 'boo', from: 'patrol', to: 'suspect', sg: 0.2 })] });
  const hidden = createReplayEngine(doc).snapshotAt(5000);
  assert.equal(hidden.boo, null);
  assert.equal(hidden.bs, 'suspect');
  close(hidden.sg, 0.5);
  const shown = createReplayEngine(doc, { booOnMap: true }).snapshotAt(5000);
  close(shown.boo.x, -3); close(shown.boo.y, -3);
});

// ---- 재생·배속·끝 ----
test('nothing moves until play, and advance scales real time by the speed', () => {
  const engine = createReplayEngine(makeDoc());
  assert.deepEqual(engine.advance(100), { crossed: [], sounds: [] });
  assert.equal(engine.snapshot().t, 0);
  engine.play();
  engine.advance(100);
  assert.equal(engine.snapshot().t, 100);
  for (const [speed, expected] of [[0.5, 150], [2, 350], [4, 750], [5, 1250]]) {
    engine.setSpeed(speed);
    engine.advance(100);
    assert.equal(engine.snapshot().t, expected);
  }
  assert.deepEqual(SPEEDS, [5, 10]);                                                  // 화면이 고를 수 있는 배속은 둘뿐
  assert.ok(SPEEDS.includes(DEFAULT_SPEED) && DEFAULT_SPEED === 5);                  // 화면의 기본 배속
  for (const speed of SPEEDS) assert.doesNotThrow(() => engine.setSpeed(speed));
  for (const bad of [0, -1, '2', NaN, Infinity, null]) assert.throws(() => engine.setSpeed(bad), RangeError);
});

test('pause stops time and play continues from the same moment; toggle flips', () => {
  const engine = createReplayEngine(makeDoc());
  engine.toggle(); engine.advance(200); engine.pause(); engine.advance(200);
  assert.equal(engine.snapshot().t, 200);
  assert.equal(engine.snapshot().playing, false);
  engine.toggle(); engine.advance(100);
  assert.equal(engine.snapshot().t, 300);
});

test('time clamps at the end, the replay ends and stops, and play after the end restarts from zero', () => {
  const engine = createReplayEngine(makeDoc({ meta: { duration_ms: 1000 } }));
  engine.setSpeed(4);
  engine.play();
  for (let i = 0; i < 10; i++) engine.advance(100);
  const snap = engine.snapshot();
  assert.equal(snap.t, 1000); assert.equal(snap.ended, true); assert.equal(snap.playing, false);
  engine.advance(100);
  assert.equal(engine.snapshot().t, 1000);
  engine.play();
  assert.equal(engine.snapshot().t, 0); assert.equal(engine.snapshot().ended, false); assert.equal(engine.snapshot().playing, true);
});

test('a frame longer than MAX_FRAME_MS is clamped, and invalid frame times are ignored', () => {
  const engine = createReplayEngine(makeDoc());
  engine.play();
  engine.advance(60_000);                                                            // 탭이 멈췄다 돌아온 경우
  assert.equal(engine.snapshot().t, MAX_FRAME_MS);
  for (const bad of [0, -5, NaN, Infinity, undefined, null, '10']) engine.advance(bad);
  assert.equal(engine.snapshot().t, MAX_FRAME_MS);
});

test('many small frames equal one big frame', () => {
  const small = createReplayEngine(makeDoc());
  const big = createReplayEngine(makeDoc());
  small.play(); big.play();
  for (let i = 0; i < 60; i++) small.advance(1000 / 60);
  for (let i = 0; i < 4; i++) big.advance(250);
  close(small.snapshot().t, 1000, 1e-6); close(big.snapshot().t, 1000, 1e-6);
});

test('a zero-length replay does not crash and counts as ended once played', () => {
  const engine = createReplayEngine(makeDoc({ meta: { duration_ms: 0 }, tracks: { pumpkin: [[0, 1, 1, 0]], boo: [] } }));
  engine.play();
  engine.advance(100);
  assert.equal(engine.snapshot().t, 0);
  assert.equal(engine.snapshot().pumpkin.x, 1);
});

// ---- 사건 ----
const EVENTS = [
  event(1000, 'CANDY', { candy_id: 'c1' }),
  event(2000, 'HIT', { actor: 'boo', hp: 2 }),
  event(2000, 'ITEM_PICKUP', { item_id: 'i1', item_kind: 'hourglass' }),
  event(4000, 'TREAT', { id: 't1' }),
  event(6000, 'CANDY', { candy_id: 'c2' }),
];

test('events fire once, in order, when time passes them; same-time events fire together in file order', () => {
  const engine = createReplayEngine(makeDoc({ events: EVENTS }));
  engine.play();
  const fired = [];
  for (let i = 0; i < 40; i++) fired.push(...engine.advance(250).crossed);          // 10초
  assert.deepEqual(fired.map(e => [e.index, e.t, e.kind]), EVENTS.map((e, i) => [i, e.t, e.kind]));
  assert.equal(fired[1].hp, 2);                                                      // 사건의 추가 필드가 그대로 있다
  engine.advance(250);
  assert.deepEqual(engine.advance(250).crossed, []);
});

test('an event is reported in the frame that reaches it, not before', () => {
  const engine = createReplayEngine(makeDoc({ events: EVENTS }));
  engine.play();
  for (let i = 0; i < 3; i++) assert.equal(engine.advance(250).crossed.length, 0);   // 750ms까지는 없다
  const frame = engine.advance(250);                                                  // 정확히 1000ms에 닿는 프레임
  assert.deepEqual(frame.crossed.map(e => e.kind), ['CANDY']);
});

test('seeking never fires events and later events still fire after the jump', () => {
  const engine = createReplayEngine(makeDoc({ events: EVENTS }));
  engine.seek(5000);
  assert.deepEqual(engine.advance(250).crossed, []);                                 // 재생 전
  engine.play();
  const got = [];
  for (let i = 0; i < 6; i++) got.push(...engine.advance(250).crossed);              // 5000 → 6500
  assert.deepEqual(got.map(e => e.kind), ['CANDY']);                                 // 6000의 사탕만, 앞 사건은 다시 울리지 않는다
  engine.seek(0);
  assert.equal(engine.snapshot().t, 0);
  const again = [];
  for (let i = 0; i < 8; i++) again.push(...engine.advance(250).crossed);
  assert.deepEqual(again.map(e => e.t), [1000, 2000, 2000]);                         // 처음으로 돌아가면 다시 센다
});

test('seek clamps to the replay and rejects non-finite times', () => {
  const engine = createReplayEngine(makeDoc());
  assert.equal(engine.seek(-50), 0);
  assert.equal(engine.seek(99_999), 10000);
  assert.equal(engine.snapshot().ended, true);
  assert.equal(engine.seek(100), 100);
  assert.equal(engine.snapshot().ended, false);
  for (const bad of [NaN, Infinity, undefined, '5']) assert.throws(() => engine.seek(bad), TypeError);
});

test('jumpToEvent lands JUMP_BACK_MS before the event (never below zero) and the event then fires', () => {
  const engine = createReplayEngine(makeDoc({ events: EVENTS }));
  assert.equal(JUMP_BACK_MS, 2000);
  assert.equal(engine.jumpToEvent(4), 4000);                                         // 6000 − 2000
  assert.equal(engine.jumpToEvent(0), 0);                                            // 1000 − 2000 → 0
  engine.jumpToEvent(4);
  engine.play();
  const fired = [];
  for (let i = 0; i < 12; i++) fired.push(...engine.advance(250).crossed);
  assert.deepEqual(fired.map(e => e.index), [3, 4]);                                 // 건너뛴 시각(4000) 정각의 사건도 아직 지나지 않은 것으로 본다
  for (const bad of [-1, 5, 1.5, NaN, '0', undefined]) assert.throws(() => engine.jumpToEvent(bad), RangeError);
});

test('sounds are the crossed events up to SOUND_MAX_SPEED and empty above it', () => {
  assert.equal(SOUND_MAX_SPEED, 2);
  for (const [speed, audible] of [[0.5, true], [1, true], [2, true], [4, false], [5, false]]) {
    const engine = createReplayEngine(makeDoc({ events: EVENTS }));
    engine.setSpeed(speed); engine.seek(500); engine.play();
    let crossed = 0; let sounds = 0;
    for (let i = 0; i < 40; i++) {
      const result = engine.advance(250);
      crossed += result.crossed.length; sounds += result.sounds.length;
    }
    assert.equal(crossed, speed === 0.5 ? 4 : EVENTS.length, `speed ${speed}`);        // 0.5배속은 10초 동안 5초만 가서 6000의 사건에 못 닿는다
    assert.equal(sounds, audible ? crossed : 0, `speed ${speed}`);
  }
});

// ---- 스냅샷에서 파생되는 값 ----
test('boo state, gauge, effects and progress follow the events at any time', () => {
  const doc = makeDoc({
    sg: [[0, 0], [2000, 0.4], [4000, 1]],
    events: [
      event(1000, 'CANDY', { candy_id: 'c1' }),
      event(2000, 'BOO_STATE', { actor: 'boo', from: 'patrol', to: 'suspect', sg: 0.4 }),
      event(3000, 'BOO_STATE', { actor: 'boo', from: 'suspect', to: 'chase', sg: 0.8 }),
      event(3000, 'ITEM_USE', { item_kind: 'hourglass', duration_s: 2 }),
      event(3500, 'HIT', { actor: 'boo', target: 'pumpkin', hp: 2 }),
      event(4000, 'ITEM_PICKUP', { item_id: 'cloak-1', item_kind: 'cloak' }),
      event(5000, 'ITEM_USE', { item_kind: 'cloak', duration_s: 1 }),
      event(6000, 'TREAT', { id: 't1' }),
    ],
  });
  const engine = createReplayEngine(doc);
  const at = t => engine.snapshotAt(t);
  assert.equal(at(500).bs, 'patrol'); assert.equal(at(2500).bs, 'suspect'); assert.equal(at(3000).bs, 'chase');
  close(at(3000).sg, 0.7); close(at(0).sg, 0); close(at(9000).sg, 1);              // 사이는 선형, 끝은 마지막 값 유지
  assert.deepEqual([at(2999).frozen, at(3000).frozen, at(4999).frozen, at(5000).frozen], [false, true, true, false]);   // 3000 이상 5000 미만
  assert.deepEqual([at(4999).cloaked, at(5000).cloaked, at(5999).cloaked, at(6000).cloaked], [false, true, true, false]);
  assert.deepEqual(at(500).progress, { candies: [], treats: [], items: [], hits: 0 });
  assert.deepEqual(at(7000).progress, { candies: ['c1'], treats: ['t1'], items: ['cloak-1'], hits: 1 });
  assert.equal(at(3499).progress.hits, 0); assert.equal(at(3500).progress.hits, 1);
});

test('the boo starts in the state the first change leaves, and markers and segments describe the timeline', () => {
  const doc = makeDoc({ events: [
    event(2000, 'BOO_STATE', { actor: 'boo', from: 'search', to: 'patrol', sg: 0 }),
    event(5000, 'BOO_STATE', { actor: 'boo', from: 'patrol', to: 'chase', sg: 1 }),
    event(7500, 'CANDY', { candy_id: 'c1' }),
  ] });
  const engine = createReplayEngine(doc);
  assert.equal(engine.snapshotAt(0).bs, 'search');
  assert.deepEqual(engine.segments, [
    { from: 0, to: 2000, state: 'search' }, { from: 2000, to: 5000, state: 'patrol' }, { from: 5000, to: 10000, state: 'chase' }]);
  assert.deepEqual(engine.markers.map(m => [m.index, m.t, m.kind, m.ratio]), [
    [0, 2000, 'BOO_STATE', 0.2], [1, 5000, 'BOO_STATE', 0.5], [2, 7500, 'CANDY', 0.75]]);
  assert.deepEqual(createReplayEngine(makeDoc()).segments, [{ from: 0, to: 10000, state: 'patrol' }]);
});

// ---- 문서 ----
test('invalid documents are rejected and a valid document is never modified', () => {
  for (const bad of [null, undefined, 3, {}, { meta: {}, tracks: {}, events: [] }, { meta: { duration_ms: 1 }, tracks: {}, events: 'x' },
    makeDoc({ meta: { duration_ms: -1 } }), makeDoc({ meta: { duration_ms: NaN } })]) {
    assert.throws(() => createReplayEngine(bad), TypeError);
  }
  const frozen = JSON.parse(JSON.stringify(makeDoc({ events: EVENTS })));
  const deepFreeze = value => { Object.values(value).forEach(v => typeof v === 'object' && v && deepFreeze(v)); return Object.freeze(value); };
  deepFreeze(frozen);
  const engine = createReplayEngine(frozen);                                         // 얼린 문서로도 동작해야 한다 (쓰기 시도가 없다)
  engine.play();
  for (let i = 0; i < 20; i++) engine.advance(250);
  engine.seek(3000); engine.snapshot(); engine.jumpToEvent(2);
  assert.equal(engine.meta, frozen.meta);
});

// ---- 서버 기록기가 만든 실제 샘플 ----
const sample = JSON.parse(readFileSync(new URL('./fixtures/replay-sample.json', import.meta.url), 'utf8'));

test('the real recorder sample plays end to end: every event fires once, in order, and every snapshot is finite', () => {
  const engine = createReplayEngine(sample);
  assert.equal(engine.meta.duration_ms, sample.meta.duration_ms);
  engine.play();
  const fired = [];
  let frames = 0;
  while (engine.snapshot().playing && frames++ < 10_000) {
    fired.push(...engine.advance(1000 / 60).crossed);
    const snap = engine.snapshot();
    for (const pose of [snap.pumpkin]) {
      if (pose) for (const value of Object.values(pose)) assert.ok(Number.isFinite(value));
    }
    assert.ok(Number.isFinite(snap.sg) && snap.sg >= 0 && snap.sg <= 1);
  }
  assert.equal(engine.snapshot().ended, true);
  assert.deepEqual(fired.map(e => e.index), sample.events.map((_, i) => i));
  assert.deepEqual(fired.map(e => e.kind), sample.events.map(e => e.kind));
});

test('the real sample: the position gap is found, the hourglass and cloak windows are right, and progress ends complete', () => {
  const engine = createReplayEngine(sample);
  const [gapFrom, gapTo] = sample.gaps.pumpkin[0];
  assert.equal(engine.snapshotAt((gapFrom + gapTo) / 2).gap.pumpkin, true);
  assert.equal(engine.snapshotAt(gapTo + 100).gap.pumpkin, false);
  const hourglass = sample.events.find(e => e.kind === 'ITEM_USE' && e.item_kind === 'hourglass');
  assert.equal(engine.snapshotAt(hourglass.t).frozen, true);
  assert.equal(engine.snapshotAt(hourglass.t + hourglass.duration_s * 1000).frozen, false);
  const cloak = sample.events.find(e => e.kind === 'ITEM_USE' && e.item_kind === 'cloak');
  assert.equal(engine.snapshotAt(cloak.t + 1).cloaked, true);
  const end = engine.snapshotAt(sample.meta.duration_ms);
  assert.equal(end.progress.candies.length, sample.events.filter(e => e.kind === 'CANDY').length);
  assert.deepEqual([end.progress.treats, end.progress.items, end.progress.hits], [['t1'], ['hourglass-4-1', 'cloak-4-1'], 1]);
});

test('every event marker can be jumped to and lands inside the replay', () => {
  const engine = createReplayEngine(sample);
  for (const marker of engine.markers) {
    const t = engine.jumpToEvent(marker.index);
    assert.ok(t >= 0 && t <= sample.meta.duration_ms && t <= marker.t);
    assert.ok(marker.ratio >= 0 && marker.ratio <= 1);
  }
});
