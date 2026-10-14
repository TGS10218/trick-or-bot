// GameEngine 의 서버 메시지 처리(일시정지·HUD·펌킨 걸음·아이템 키 1·2·토스트)를 검사.

import assert from 'node:assert/strict';
import test from 'node:test';

// Canvas assets are initialized at import time; these tests exercise only WS state/time handling.
const canvasContext = new Proxy({}, {
  get(target, key) {
    return target[key] ?? (() => ({ addColorStop() {} }));
  },
});
globalThis.document = { createElement: () => ({ getContext: () => canvasContext }) };
const { GameEngine } = await import('../src/game/engine.js');

function fixture() {
  const engine = new GameEngine({
    lv: 1, video: { getContext: () => canvasContext }, minimap: {}, onChange() {},
  });
  engine.drawMinimap = () => {};
  let now = 100;
  engine.serverNow = () => now;
  return { engine, time: value => { now = value; }, receive: message => engine.onGameMessage(JSON.stringify(message)) };
}

test('server pause freezes elapsed time and resume continues from the supplied start time', () => {
  const { engine, time, receive } = fixture();
  receive({ t: 'st', s: 'run', t0: 95, dur: 20 });
  assert.equal(engine.remainingSec(), 15);
  time(102);
  receive({ t: 'st', s: 'paused', t0: 95, dur: 20, el: 7 });
  time(142);
  assert.equal(engine.remainingSec(), 13);
  receive({ t: 'st', s: 'run', t0: 135, dur: 20 });
  assert.equal(engine.remainingSec(), 13);
  time(143);
  assert.equal(engine.remainingSec(), 12);
  receive({ t: 'st', s: 'clear', t0: 135, dur: 20, el: 8 });
  time(1000);
  assert.equal(engine.remainingSec(), 12);
  assert.equal(engine.game.s, 'clear');
});

test('Boo animation waits for received HUD state and does not infer behavior from motion or detection', () => {
  const { engine, receive } = fixture();
  engine.connected = true;
  assert.equal(engine.hud.bs, 'patrol', 'the existing HUD default is preserved');
  assert.equal(engine.snapshot().booState, null, 'the HUD default is not a received animation state');
  receive({ t: 'p', b: [1, 2, 0] });
  receive({ t: 'det', b: [0.5, 0.5, 0.2, 0.2] });
  assert.equal(engine.snapshot().booState, null);

  for (const [bs, state] of [['patrol', 1], ['suspect', 2], ['chase', 3], ['search', 4]]) {
    receive({ t: 'hud', hp: 3, max: 3, bs, sg: 0.5, cc: 0 });
    assert.equal(engine.snapshot().booState, state);
    assert.equal(engine.snapshot().hud.bs, bs, 'HUD/audio keep the original server string');
    receive({ t: 'p', b: [1, 2, 0] });
    receive({ t: 'det', b: null });
    assert.equal(engine.snapshot().booState, state, 'stopping or losing detection does not override behavior');
  }

  for (const bs of [null, undefined, 0, 3, '0', 'CHASE', 'return', {}, true]) {
    receive({ t: 'hud', hp: 3, max: 3, bs, sg: 0, cc: 0 });
    assert.equal(engine.snapshot().booState, null, `unsupported HUD state ${String(bs)} remains unknown`);
    assert.deepEqual(engine.hud.bs, bs);
  }
});

test('round reset clears old Boo input before its fresh HUD, then preserves it through st and pause updates', () => {
  const { engine, receive } = fixture();
  engine.connected = true;
  receive({ t: 'st', s: 'run', round: 'old', t0: 95, dur: 20 });
  receive({ t: 'hud', bs: 'chase' });
  assert.equal(engine.snapshot().booState, 3);

  // The backend resets in this order; HUD is sent before the new st packet.
  receive({ t: 'cds', ids: [] });
  assert.equal(engine.snapshot().booState, null);
  assert.equal(engine.hud.bs, 'chase', 'animation reset does not alter existing HUD semantics');
  receive({ t: 'tzs', ids: [] });
  receive({ t: 'gt', op: null, dw: null, need: 0 });
  receive({ t: 'hud', bs: 'patrol' });
  receive({ t: 'interactions', round: 'new', items: [], effects: {} });
  receive({ t: 'st', s: 'run', round: 'new', t0: 100, dur: 20 });
  assert.equal(engine.snapshot().booState, 1, 'new-round HUD is not discarded by its later st packet');
  receive({ t: 'hud', bs: 'suspect' });
  receive({ t: 'st', s: 'paused', round: 'new', t0: 100, dur: 20, el: 4 });
  assert.equal(engine.snapshot().booState, 2, 'pause controls playback, not the reported behavior');
  receive({ t: 'st', s: 'run', round: 'new', t0: 110, dur: 20 });
  assert.equal(engine.snapshot().booState, 2);
});

test('Pumpkin walking follows received displacement with jitter and stop hysteresis, never input bits or yaw', t => {
  const { engine, receive } = fixture();
  engine.connected = true;
  let now = 1000;
  t.mock.method(performance, 'now', () => now);
  receive({ t: 'st', s: 'run', round: 'r', dur: 20 });
  const pose = (a) => { now += 200; receive({ t: 'p', a }); };
  const moving = () => engine.snapshot().pumpkinAnimation.moving;
  engine.mask = 1;
  pose([0, 0, 0]); assert.equal(moving(), false, 'first pose establishes a baseline even with a held movement key');
  pose([0.001, 0.002, 1]); assert.equal(moving(), false, 'small position noise and turning do not walk');
  pose([0.01, 0, 1]); pose([0, 0, 1]); pose([0.01, 0, 1]);
  assert.equal(moving(), false, '1 cm quantization jitter cannot start WALK');
  engine.mask = 0;
  pose([0.03, 0.002, 1]); assert.equal(moving(), true, 'observed movement walks even without local input');
  pose([0.03, 0.002, 1]); assert.equal(moving(), true, 'one stationary 5 Hz sample does not flicker');
  pose([0.031, 0.002, 1]); assert.equal(moving(), false, 'normal-speed walking stops after 400 ms without displacement');
  pose([0.08, 0.002, 1]); assert.equal(moving(), true);
  receive({ t: 'st', s: 'paused', round: 'r', dur: 20 });
  assert.equal(moving(), false);
  pose([0.10, 0.002, 1]); assert.equal(moving(), false, 'paused pose updates cannot walk');
  receive({ t: 'st', s: 'run', round: 'r', dur: 20 });
  pose([0.14, 0.002, 1]); assert.equal(moving(), false, 'resume starts from a fresh pose baseline');
  pose([0.18, 0.002, 1]); assert.equal(moving(), true);
  receive({ t: 'st', s: 'clear', round: 'r', dur: 20 });
  assert.equal(moving(), false);
});

test('slow Pumpkin movement accumulates from its stationary anchor rather than requiring a large single step', t => {
  const { engine, receive } = fixture();
  engine.connected = true;
  let now = 1000;
  t.mock.method(performance, 'now', () => now);
  receive({ t: 'st', s: 'run', round: 'r', dur: 20 });
  for (const x of [0, 0.01, 0.01]) {
    now += 200; receive({ t: 'p', a: [x, 0, 0] });
    assert.equal(engine.snapshot().pumpkinAnimation.moving, false);
  }
  now += 200; receive({ t: 'p', a: [0.02, 0, 0] });
  assert.equal(engine.snapshot().pumpkinAnimation.moving, true);
});

test('rounded 1 cm/s movement stays WALK through stationary 5 Hz samples and stops within its learned interval', t => {
  const { engine, receive } = fixture();
  engine.connected = true;
  let now = 1000;
  t.mock.method(performance, 'now', () => now);
  receive({ t: 'st', s: 'run', round: 'r', dur: 20 });
  let started = false;
  let samplesWalking = 0;
  for (let elapsed = 0; elapsed <= 12000; elapsed += 200) {
    now = 1000 + elapsed;
    const x = Math.round(elapsed / 1000 * 0.01 * 100) / 100;
    const a = [x, 0, elapsed / 1000];
    receive({ t: 'p', a });
    const moving = engine.snapshot().pumpkinAnimation.moving;
    if (started) {
      assert.equal(moving, true, `quantized low-speed motion must not restart WALK at ${elapsed} ms`);
      samplesWalking++;
    }
    started ||= moving;
    assert.deepEqual(engine.pose, a, 'animation hysteresis leaves received robot coordinates untouched');
  }
  assert.ok(started && samplesWalking >= 50, 'at least ten seconds of continuous WALK after confirmed start');
  let stopDelay = 0;
  while (engine.snapshot().pumpkinAnimation.moving && stopDelay < 1400) {
    now += 200; stopDelay += 200;
    receive({ t: 'p', a: [0.12, 0, 0] });
  }
  assert.equal(engine.snapshot().pumpkinAnimation.moving, false);
  assert.ok(stopDelay <= 1200, 'slow movement grace is bounded even while unchanged poses keep arriving');
  for (let i = 0; i < 30; i++) {
    now += 200;
    receive({ t: 'p', a: [0.12 + (i % 2) * 0.01, 0, i] });
    assert.equal(engine.snapshot().pumpkinAnimation.moving, false, 'one-centimeter jitter and rotation after stopping remain IDLE');
  }
});

test('normal movement stops promptly after a long idle and quantization jitter cannot prolong it indefinitely', t => {
  const { engine, receive } = fixture();
  engine.connected = true;
  let now = 1000;
  t.mock.method(performance, 'now', () => now);
  receive({ t: 'st', s: 'run', round: 'r', dur: 20 });
  const pose = a => { now += 200; receive({ t: 'p', a }); };
  const moving = () => engine.snapshot().pumpkinAnimation.moving;
  for (let i = 0; i < 40; i++) pose([0, 0, i]);
  pose([0.1, 0, 0]); assert.equal(moving(), true);
  pose([0.1, 0, 0]); assert.equal(moving(), true);
  pose([0.1, 0, 0]); assert.equal(moving(), false, 'idle duration must not become a long walking stop delay');
  for (const x of [0.2, 0.3, 0.4]) pose([x, 0, 0]);
  assert.equal(moving(), true);
  for (let i = 0; i < 20; i++) pose([0.4 - (i % 2) * 0.01, 0, i]);
  assert.equal(moving(), false, 'back-and-forth rounded positions are not accumulated as continuous travel');
  pose([0.36, 0, 0]); assert.equal(moving(), true, 'confirmed movement in the reverse direction still starts walking');
  receive({ t: 'cds', ids: [] });
  assert.equal(moving(), false, 'a new generation clears the learned motion interval');
  pose([9, 0, 0]); assert.equal(moving(), false, 'reset first pose is a baseline');
  pose([9.1, 0, 0]); assert.equal(moving(), true);
  pose([9.1, 0, 0]); pose([9.1, 0, 0]); assert.equal(moving(), false);
});

test('learned slow-walk grace never extends the separate missing-pose deadline', t => {
  const { engine, receive } = fixture();
  engine.connected = true;
  let now = 1000;
  t.mock.method(performance, 'now', () => now);
  receive({ t: 'st', s: 'run', round: 'r', dur: 20 });
  for (let elapsed = 0; elapsed <= 3000; elapsed += 200) {
    now = 1000 + elapsed;
    receive({ t: 'p', a: [Math.round(elapsed / 1000) / 100, 0, 0] });
  }
  assert.equal(engine.snapshot().pumpkinAnimation.moving, true);
  now += 651;
  assert.equal(engine.snapshot().pumpkinAnimation.moving, false, 'pose silence takes precedence over low-speed grace');
  receive({ t: 'p', a: [3, 0, 0] });
  assert.equal(engine.snapshot().pumpkinAnimation.moving, false, 'a returning feed cannot connect motion across a gap');
  now += 200; receive({ t: 'p', a: [3.1, 0, 0] });
  assert.equal(engine.snapshot().pumpkinAnimation.moving, true);
  now += 200; receive({ t: 'p', a: [3.1, 0, 0] });
  now += 200; receive({ t: 'p', a: [3.1, 0, 0] });
  assert.equal(engine.snapshot().pumpkinAnimation.moving, false, 'stale feed clears the old slow-speed interval');
});

test('missing or stale Pumpkin pose idles only the animation and a returning pose starts a new baseline', t => {
  const { engine, receive } = fixture();
  engine.connected = true;
  let now = 1000;
  t.mock.method(performance, 'now', () => now);
  receive({ t: 'st', s: 'run', round: 'r', dur: 20 });
  const pose = a => { now += 200; receive({ t: 'p', a }); };
  pose([0, 0, 0]); pose([0.1, 0, 0]);
  assert.equal(engine.snapshot().pumpkinAnimation.moving, true);
  receive({ t: 'p', b: [5, 5, 0] });
  assert.equal(engine.snapshot().pumpkinAnimation.moving, false);
  assert.deepEqual(engine.pose, [0.1, 0, 0], 'the original last-valid display pose remains intact');
  pose([2, 0, 0]); assert.equal(engine.snapshot().pumpkinAnimation.moving, false);
  pose([2.1, 0, 0]); assert.equal(engine.snapshot().pumpkinAnimation.moving, true);
  const before = engine.snapshot().pumpkinAnimation;
  now = before.movingUntil + 1;
  assert.equal(engine.snapshot().pumpkinAnimation.moving, false, 'a silent pose feed expires for animation only');
  assert.equal(engine.game.s, 'run'); assert.deepEqual(engine.pose, [2.1, 0, 0]);
  pose([9, 0, 0]); assert.equal(engine.snapshot().pumpkinAnimation.moving, false);
  pose([9.1, 0, 0]); assert.equal(engine.snapshot().pumpkinAnimation.moving, true);
  receive({ t: 'p', a: null });
  assert.equal(engine.snapshot().pumpkinAnimation.moving, false);
  assert.deepEqual(engine.pose, [9.1, 0, 0]);
});

test('Pumpkin animation queues distinct candy, collected item and hit events across batched updates', () => {
  const { engine, receive } = fixture();
  engine.connected = true;
  receive({ t: 'st', s: 'run', round: 'r', dur: 20 });
  receive({ t: 'cds', ids: ['old-candy'] });
  const items = (list) => receive({ t: 'interactions', status: 'authoritative', round: 'r', items: list });
  items([{ id: 'old-item', collected: true, held: true }, { id: 'cloak', collected: false, held: false }]);
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, [], 'snapshots restore history without celebrations');
  receive({ t: 'cd', id: 'old-candy', n: 1, ts: 100 });
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, [], 'a replay of a snapshot candy stays silent');
  receive({ t: 'cd', id: 'new-candy', n: 2, ts: 100 });
  receive({ t: 'cd', id: 'new-candy', n: 2, ts: 100 });
  items([{ id: 'old-item', collected: true, held: false }, { id: 'cloak', collected: true, held: false }]);
  receive({ t: 'hit', hp: 2 });
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, [
    { id: 1, type: 'CANDY_COLLECTED' }, { id: 2, type: 'ITEM_COLLECTED' }, { id: 3, type: 'HIT' },
  ], 'a cloak collected between two snapshots is a pickup even if the held flag was never observed');
  items([{ id: 'old-item', collected: true, held: true }, { id: 'cloak', collected: true, held: false }]);
  assert.equal(engine.snapshot().pumpkinAnimation.events.length, 3, 'held toggles and repeated snapshots do not replay pickups');
  receive({ t: 'hud', hp: 1, max: 3, bs: 'patrol' });
  assert.equal(engine.snapshot().pumpkinAnimation.events.length, 3, 'a reconnect HP snapshot is not a hit event');
  const oldSnapshot = engine.snapshot().pumpkinAnimation;
  receive({ t: 'hit', hp: 1 });
  assert.equal(oldSnapshot.events.length, 3, 'previous emitted snapshots are immutable');
  assert.equal(engine.snapshot().pumpkinAnimation.events.at(-1).id, 4);
});

test('Pumpkin reset follows backend cds→interactions→events→st ordering without losing new-round events', () => {
  const { engine, receive } = fixture();
  const interactions = (round, collected) => receive({ t: 'interactions', round, status: 'authoritative',
    items: [{ id: 'item', collected }] });
  receive({ t: 'st', s: 'run', round: 'old', dur: 20 });
  receive({ t: 'cds', ids: [] });
  interactions('old', false); interactions('old', true);
  receive({ t: 'cd', id: 'candy', n: 1, ts: 100 });
  receive({ t: 'st', s: 'over', round: 'old', dur: 20 });
  const old = engine.snapshot().pumpkinAnimation;
  receive({ t: 'cds', ids: [] });
  const generation = engine.snapshot().pumpkinAnimation.generation;
  assert.ok(generation > old.generation);
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, []);
  interactions('new', false); interactions('new', true);
  receive({ t: 'cd', id: 'candy', n: 1, ts: 110 });
  receive({ t: 'hit', hp: 2 });
  const pendingEvents = engine.snapshot().pumpkinAnimation.events;
  receive({ t: 'st', s: 'run', round: 'new', dur: 20 });
  assert.equal(engine.snapshot().pumpkinAnimation.generation, generation);
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, pendingEvents);
  assert.deepEqual(pendingEvents.map(event => event.type), ['ITEM_COLLECTED', 'CANDY_COLLECTED', 'HIT']);
  assert.ok(pendingEvents[0].id > old.events.at(-1).id, 'event IDs remain monotonic across round boundaries');
  interactions('unexpected-round', true);
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, pendingEvents, 'a changed-round item snapshot is a new silent baseline');
});

test('Pumpkin animation event history is bounded while preserving all distinct recent messages', () => {
  const { engine, receive } = fixture();
  for (let i = 0; i < 40; i++) receive({ t: 'cd', id: `c${i}`, n: i + 1, ts: 100 });
  const { events } = engine.snapshot().pumpkinAnimation;
  assert.equal(events.length, 32);
  assert.deepEqual(events.map(event => event.id), Array.from({ length: 32 }, (_, i) => i + 9));
});

test('candy totals, countdown and gate animation never create a local game result', () => {
  const { engine, time, receive } = fixture();
  engine.session = { candies: [{ id: 'server-candy' }] };
  receive({ t: 'st', s: 'run', t0: 95, dur: 20 });
  receive({ t: 'cds', ids: ['server-candy'] });
  assert.equal(engine.allCollected(), true);
  assert.equal(engine.gateProgress(), 0);
  assert.equal(engine.game.s, 'run');
  receive({ t: 'gt', op: 100, dw: null, need: 0 });
  assert.equal(engine.gateProgress(), 1);
  assert.equal(engine.game.s, 'run');
  time(1000);
  assert.equal(engine.remainingSec(), 0);
  assert.equal(engine.game.s, 'run');
  receive({ t: 'st', s: 'clear', t0: 95, dur: 20, el: 5 });
  assert.equal(engine.game.s, 'clear');
});

test('exit artwork yaw and legacy front offset never move the zone center', () => {
  const { engine } = fixture();
  engine.session = { gate: { x: 12, y: -9, yaw: Math.PI / 2, front: 2, zoneR: 0.7 } };
  assert.deepEqual(engine.gateFront(), [12, -9]);
});

function browserFixture(t) {
  const instances = [];
  class Socket {
    static OPEN = 1;
    constructor(url) { this.url = url; this.readyState = 0; instances.push(this); }
    send() {}
    close() { this.readyState = 3; this.onclose?.(); }
  }
  for (const [name, value] of Object.entries({
    WebSocket: Socket, location: { protocol: 'http:', host: 'fixture.invalid' },
    removeEventListener() {}, createImageBitmap: async () => ({ close() {} }),
  })) {
    const before = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { configurable: true, writable: true, value });
    t.after(() => before ? Object.defineProperty(globalThis, name, before) : delete globalThis[name]);
  }
  document.removeEventListener = () => {};
  return instances;
}

for (const failure of ['close', 'error']) test(`game socket ${failure} clears only webcam warnings until a fresh snapshot`, t => {
  const sockets = browserFixture(t), queued = [];
  t.mock.method(globalThis, 'setTimeout', callback => { queued.push(callback); return queued.length; });
  t.mock.method(globalThis, 'clearTimeout', () => {});
  const { engine } = fixture();
  engine.connectGame();
  const first = sockets[0]; first.readyState = 1; first.onopen();
  const send = (socket, message) => socket.onmessage({ data: JSON.stringify(message) });
  const packet = { t: 'interactions', round: 'r', status: 'authoritative',
    treat: [{ id: 't1', stage: 2, completed: false }],
    webcams: [{ id: 'left', detected: true, target: { x: 1, y: 2 } }, { id: 'right', detected: true, target: null }],
    items: [{ id: 'h1', collected: true, held: true }], effects: { boo_frozen: true, freeze_remaining_s: 8 } };
  send(first, { t: 'st', s: 'run', round: 'r', dur: 240 });
  send(first, packet);
  send(first, { t: 'hud', hp: 2, max: 3, bs: 'patrol', sg: 0.2, cc: 1 });
  const before = engine.snapshot();
  if (failure === 'error') {
    first.close = () => { first.readyState = 3; }; // close event may arrive much later
    first.onerror();
  } else first.close();
  const after = engine.snapshot();
  assert.equal(after.connected, false);
  assert.deepEqual(after.interactions.webcams, [
    { id: 'left', detected: false, target: null }, { id: 'right', detected: false, target: null },
  ]);
  assert.deepEqual(after.hud, { ...before.hud, cc: 0 });
  for (const key of ['treat', 'items', 'effects', 'round', 'status']) {
    assert.deepEqual(after.interactions[key], before.interactions[key], `${key} survives disconnect`);
  }
  assert.equal(before.interactions.webcams[0].detected, true, 'emitted snapshots are immutable');
  send(first, packet);
  send(first, { t: 'hud', cc: 1 });
  assert.equal(engine.snapshot().hud.cc, 0, 'old connection cannot restore warning');
  assert.equal(engine.snapshot().interactions.webcams[0].detected, false);
  first.onclose();
  assert.equal(queued.length, 1, 'error and delayed close schedule a single reconnect');
  queued[0]();
  const second = sockets[1]; second.readyState = 1; second.onopen();
  assert.equal(engine.snapshot().interactions.webcams[0].detected, false, 'opening a socket does not reuse detection');
  assert.equal(engine.snapshot().hud.cc, 0);
  send(second, { ...packet, webcams: [{ id: 'left', detected: false, target: null }, { id: 'right', detected: true, target: null }] });
  assert.equal(engine.snapshot().interactions.initial, true);
  assert.deepEqual(engine.snapshot().interactions.webcams.map(webcam => webcam.detected), [false, true]);
  send(second, { t: 'hud', hp: 2, max: 3, bs: 'patrol', sg: 0.2, cc: 1 });
  assert.equal(engine.snapshot().hud.cc, 1);
  engine.destroy();
});

test('Boo input becomes unknown on disconnect and waits for the new socket HUD after reconnecting', t => {
  const sockets = browserFixture(t), queued = [];
  t.mock.method(globalThis, 'setTimeout', callback => { queued.push(callback); return queued.length; });
  t.mock.method(globalThis, 'clearTimeout', () => {});
  const { engine } = fixture();
  engine.connectGame();
  const first = sockets[0];
  first.readyState = 1; first.onopen();
  first.onmessage({ data: JSON.stringify({ t: 'hud', bs: 'search' }) });
  assert.equal(engine.snapshot().booState, 4);
  first.close();
  assert.equal(engine.booState, null);
  assert.equal(engine.snapshot().booState, null);
  assert.equal(engine.hud.bs, 'search', 'the pre-existing HUD remains unchanged');

  queued[0]();
  const second = sockets[1];
  second.readyState = 1; second.onopen();
  assert.equal(engine.snapshot().booState, null);
  first.onmessage({ data: JSON.stringify({ t: 'hud', bs: 'chase' }) });
  assert.equal(engine.snapshot().booState, null, 'a stale socket cannot restore the old animation');
  second.onmessage({ data: JSON.stringify({ t: 'hud', bs: 'suspect' }) });
  assert.equal(engine.snapshot().booState, 2);
  engine.destroy();
});

test('Pumpkin reconnect flushes pending events and restores collected snapshots without replaying pickups or damage', t => {
  const sockets = browserFixture(t), queued = [];
  t.mock.method(globalThis, 'setTimeout', callback => { queued.push(callback); return queued.length; });
  t.mock.method(globalThis, 'clearTimeout', () => {});
  const { engine } = fixture();
  engine.connectGame();
  let socket = sockets[0]; socket.readyState = 1; socket.onopen();
  const receive = message => socket.onmessage({ data: JSON.stringify(message) });
  receive({ t: 'st', s: 'run', round: 'r', dur: 20 });
  receive({ t: 'cds', ids: [] });
  receive({ t: 'interactions', status: 'authoritative', round: 'r', items: [{ id: 'h', collected: false }] });
  receive({ t: 'cd', id: 'c', n: 1, ts: 100 });
  receive({ t: 'hit', hp: 2 });
  const before = engine.snapshot().pumpkinAnimation;
  socket.close();
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, []);
  assert.ok(engine.snapshot().pumpkinAnimation.generation > before.generation);
  assert.equal(engine.snapshot().pumpkinAnimation.moving, false);
  queued[0](); socket = sockets[1]; socket.readyState = 1; socket.onopen();
  // Actual ws_game.py initial order: st, cds, tzs, gt, hud, interactions.
  receive({ t: 'st', s: 'run', round: 'r', dur: 20 });
  receive({ t: 'cds', ids: ['c', 'while-offline'] });
  receive({ t: 'hud', hp: 1, max: 3, bs: 'patrol' });
  receive({ t: 'interactions', status: 'authoritative', round: 'r', items: [{ id: 'h', collected: true }] });
  receive({ t: 'cd', id: 'while-offline', n: 2, ts: 101 });
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, []);
  receive({ t: 'cd', id: 'fresh', n: 3, ts: 102 });
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, [{ id: before.events.at(-1).id + 1, type: 'CANDY_COLLECTED' }]);
  engine.destroy();
});

test('destroy cancels reconnects and already queued callbacks cannot create duplicate sockets or reset games', t => {
  const sockets = browserFixture(t), queued = new Map(), cancelled = [];
  let id = 0;
  t.mock.method(globalThis, 'setTimeout', callback => { queued.set(++id, callback); return id; });
  t.mock.method(globalThis, 'clearTimeout', timer => cancelled.push(timer));
  const fetch = t.mock.method(globalThis, 'fetch', () => { throw new Error('Unexpected game reset'); });
  const { engine } = fixture();
  engine.videoOn = true;  // 카메라 보기일 때만 영상을 연결한다 (setVideo)
  engine.connectGame(); engine.connectGame();
  engine.connectVideo(); engine.connectVideo();
  assert.equal(sockets.length, 2);
  sockets.forEach(socket => socket.close());
  assert.equal(queued.size, 2);
  engine.destroy();
  for (const [timer, callback] of queued) {
    assert.ok(cancelled.includes(timer));
    callback(); // Event already queued when teardown ran.
  }
  engine.connectGame(); engine.connectVideo();
  sockets[0].onmessage({ data: JSON.stringify({ t: 'st', s: 'clear', dur: 20 }) });
  engine.onGameMessage(JSON.stringify({ t: 'st', s: 'clear', dur: 20 }));
  assert.equal(sockets.length, 2);
  assert.equal(fetch.mock.callCount(), 0);
});

test('video connects only in camera view and switching back to quarter view closes it without reconnecting', t => {
  const sockets = browserFixture(t), queued = [];
  t.mock.method(globalThis, 'setTimeout', callback => { queued.push(callback); return queued.length; });
  t.mock.method(globalThis, 'clearTimeout', () => {});
  const { engine } = fixture();
  engine.session = { candies: [] };
  engine.connectVideo();
  assert.equal(sockets.length, 0);          // 쿼터뷰: 영상 연결 없음
  engine.setVideo(true);
  assert.equal(sockets.length, 1);
  engine.setVideo(false);
  assert.equal(sockets[0].readyState, 3);   // 쿼터뷰로 돌아가면 끊고
  assert.equal(engine.wsVideo, null);
  assert.equal(queued.length, 0);           // 다시 연결하지 않는다
  engine.destroy();
});

test('gamepad left stick and d-pad become the same W/A/S/D bits as the keyboard and combine with it', t => {
  browserFixture(t);
  const { engine } = fixture();
  const sent = [];
  engine.send = (m) => sent.push(m);
  let pad = { id: 'Wireless Controller (STANDARD GAMEPAD Vendor: 054c)', connected: true, axes: [0, 0, 0, 0],
              buttons: Array.from({ length: 17 }, () => ({ pressed: false })) };
  for (const [name, value] of Object.entries({
    navigator: { getGamepads: () => [pad] }, document: { hidden: false, removeEventListener() {} },
    HTMLInputElement: class {}, HTMLTextAreaElement: class {},
  })) {
    const before = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
    t.after(() => (before ? Object.defineProperty(globalThis, name, before) : delete globalThis[name]));
  }
  try {
  engine.pollPad();
  assert.equal(engine.pad, 'Wireless Controller');
  pad.axes = [0, -0.9, 0, 0]; engine.pollPad();
  assert.equal(engine.mask, 0);                     // 시작 카운트다운(ready) 중에는 움직이지 않는다
  engine.onKeyDown({ code: 'KeyW', repeat: false, target: {}, preventDefault() {} });
  assert.equal(engine.mask, 0);                     // 키보드도 마찬가지
  engine.onKeyUp({ code: 'KeyW' });
  engine.game.s = 'run';                            // 게임이 시작되면 움직인다
  engine.pollPad();
  assert.equal(engine.mask, 1);                     // 스틱 위 = W
  pad.axes = [0.8, -0.9, 0, 0]; engine.pollPad();
  assert.equal(engine.mask, 1 | 8);                 // 위 + 오른쪽 = W + D
  pad.axes = [0.3, 0, 0, 0]; pad.buttons[13].pressed = true; engine.pollPad();
  assert.equal(engine.mask, 4);                     // 데드존 안의 스틱은 무시, 방향키 아래 = S
  engine.onKeyDown({ code: 'KeyA', repeat: false, target: {}, preventDefault() {} });
  assert.equal(engine.mask, 4 | 2);                 // 키보드 A와 합쳐진다
  pad.buttons[13].pressed = false; engine.pollPad();
  assert.equal(engine.mask, 2);                     // 패드를 떼도 키보드 A는 유지
  engine.spectator = true; pad.axes = [0, -1, 0, 0]; engine.pollPad();
  assert.equal(engine.mask, 2);                     // 관전 중에는 패드 입력을 보내지 않는다
  assert.ok(sent.every((m) => m.t === 'k' || m.t === 'h'));
  } finally {
    engine.destroy();  // 실패해도 heartbeat 타이머가 남지 않게
  }
});

test('stale socket callbacks cannot replace or mutate the current connection', t => {
  const sockets = browserFixture(t), callbacks = [];
  t.mock.method(globalThis, 'setTimeout', callback => { callbacks.push(callback); return callbacks.length; });
  t.mock.method(globalThis, 'clearTimeout', () => {});
  const { engine } = fixture();
  engine.connectGame();
  const old = sockets[0]; old.close(); callbacks[0]();
  assert.equal(sockets.length, 2);
  old.onmessage({ data: JSON.stringify({ t: 'p', a: [9, 9, 9] }) });
  old.onopen();
  assert.equal(engine.pose, null);
  assert.equal(engine.ws, sockets[1]);
  engine.destroy();
});

test('an image decoded after teardown is closed without rendering or measurement messages', async t => {
  browserFixture(t);
  let resolveBitmap, closed = 0, draws = 0;
  t.mock.method(globalThis, 'createImageBitmap', () => new Promise(resolve => { resolveBitmap = resolve; }));
  const { engine } = fixture();
  engine.drawFrame = () => { draws++; };
  engine.pending = new ArrayBuffer(44);
  const decoding = engine.decodeLatest();
  engine.destroy();
  resolveBitmap({ close() { closed++; } });
  await decoding;
  assert.equal(closed, 1);
  assert.equal(draws, 0);
  assert.equal(engine.pending, null);
  assert.equal(engine.decoding, false);
});

test('selected level is sent explicitly and other-level rounds cannot reset or contaminate it', t => {
  const { engine, receive } = fixture();
  engine.lv = 5;
  engine.session = { time: 240, candies: [{ id: 'c1' }] };
  const sent = [];
  engine.send = message => sent.push(message);
  const fetch = t.mock.method(globalThis, 'fetch', () => { throw new Error('Wrong-level reset'); });
  receive({ t: 'st', lv: 1, s: 'clear', t0: 1, dur: 240, el: 10 });
  receive({ t: 'cds', lv: 1, ids: ['c1'] });
  receive({ t: 'gt', lv: 1, op: 100, dw: null, need: 0 });
  assert.equal(engine.game.s, 'ready');
  assert.equal(engine.collected.size, 0);
  assert.equal(engine.gateProgress(), 0);
  assert.equal(fetch.mock.callCount(), 0);
  engine.sendStart();
  assert.deepEqual(sent, [{ t: 'start', lv: 5 }]);
  receive({ t: 'st', lv: 1, s: 'paused', t0: 95, dur: 240, el: 5 });
  assert.match(engine.error, /레벨 1/);
  receive({ t: 'cds', lv: 5, ids: ['c1'] });
  receive({ t: 'st', lv: 5, s: 'run', t0: 100, dur: 240 });
  assert.equal(engine.error, null);
  assert.equal(engine.game.s, 'run');
  assert.deepEqual([...engine.collected], ['c1']);
});

test('hourglass freezes the displayed timer from server elapsed without pausing input or adding time', () => {
  const { engine, receive, time } = fixture();
  receive({ t: 'st', s: 'run', round: 'r', dur: 240, t0: 90, el: 10, frozen: true });
  assert.equal(engine.remainingSec(), 230);
  time(108); assert.equal(engine.remainingSec(), 230);
  assert.equal(engine.game.s, 'run'); assert.equal(engine.game.dur, 240);
  receive({ t: 'st', s: 'paused', round: 'r', dur: 240, t0: 90, el: 10, frozen: true });
  time(200); assert.equal(engine.remainingSec(), 230);
  receive({ t: 'st', s: 'run', round: 'r', dur: 240, t0: 190, el: 10, frozen: false });
  time(201); assert.equal(engine.remainingSec(), 229);
});

test('key 1 asks the server to use a held hourglass only while running, playing and not already frozen', t => {
  const sockets = browserFixture(t);
  globalThis.HTMLInputElement ??= class {};
  globalThis.HTMLTextAreaElement ??= class {};
  const { engine, receive } = fixture();
  engine.connectGame();
  const sent = [];
  sockets[0].readyState = 1;
  sockets[0].send = raw => sent.push(JSON.parse(raw));
  const press = (code, extra = {}) => engine.onKeyDown({ code, repeat: false, target: {}, preventDefault() {}, ...extra });
  const snapshot = (held, frozen = false) => receive({ t: 'interactions', status: 'authoritative', round: 'r',
    items: [{ id: 'h', collected: held || frozen, held }], effects: { boo_frozen: frozen, freeze_remaining_s: frozen ? 7 : 0 } });
  const uses = () => sent.filter(m => m.t === 'use').length;

  receive({ t: 'st', s: 'run', round: 'r', dur: 240, t0: 90 });
  press('Digit1'); assert.equal(uses(), 0, 'nothing held yet');
  snapshot(true);
  press('Digit1'); assert.equal(uses(), 1);
  assert.deepEqual(sent.find(m => m.t === 'use'), { t: 'use', item: 'hourglass' });
  press('Numpad1'); assert.equal(uses(), 2, 'numpad 1 works as well');
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, [], 'requests alone do not animate a use that the server may reject');
  press('Digit1', { repeat: true }); assert.equal(uses(), 2, 'holding the key does not repeat');
  press('Digit1', { ctrlKey: true }); assert.equal(uses(), 2, 'browser shortcuts are left alone');
  press('KeyQ'); assert.equal(uses(), 2, 'Q is not the item key');
  snapshot(true, true);
  press('Digit1'); assert.equal(uses(), 2, 'ignored while the effect is running');
  snapshot(true);
  receive({ t: 'st', s: 'paused', round: 'r', dur: 240, t0: 90, el: 5 });
  press('Digit1'); assert.equal(uses(), 2, 'ignored while paused');
  receive({ t: 'st', s: 'run', round: 'r', dur: 240, t0: 90 });
  engine.spectator = true;
  press('Digit1'); assert.equal(uses(), 2, 'spectators cannot use items');
  engine.spectator = false;
  receive({ t: 'st', s: 'over', round: 'r', dur: 240, t0: 90, el: 50 });
  press('Digit1'); assert.equal(uses(), 2, 'ignored after the round ends');
  receive({ t: 'st', s: 'run', round: 'r2', dur: 240, t0: 190 });
  press('Digit1'); assert.equal(uses(), 3, 'works again when a held item is reported');
  assert.equal(engine.mask, 0, 'the item key never moves the robot');
});

test('key 2 asks the server to use a held cloak, and each key reacts only to its own item kind', t => {
  const sockets = browserFixture(t);
  globalThis.HTMLInputElement ??= class {};
  globalThis.HTMLTextAreaElement ??= class {};
  const { engine, receive } = fixture();
  engine.connectGame();
  const sent = [];
  sockets[0].readyState = 1;
  sockets[0].send = raw => sent.push(JSON.parse(raw));
  const press = (code, extra = {}) => engine.onKeyDown({ code, repeat: false, target: {}, preventDefault() {}, ...extra });
  const uses = () => sent.filter(m => m.t === 'use').map(m => m.item);
  const snapshot = (items, effects = {}) => receive({ t: 'interactions', status: 'authoritative', round: 'r',
    items: items.map(([id, kind, held]) => ({ id, kind, collected: true, held })),
    effects: { boo_frozen: false, freeze_remaining_s: 0, pumpkin_cloaked: false, cloak_remaining_s: 0, ...effects } });

  receive({ t: 'st', s: 'run', round: 'r', dur: 240, t0: 90 });
  press('Digit2'); assert.deepEqual(uses(), [], 'nothing held yet');
  snapshot([['h', 'hourglass', true], ['c', 'cloak', false]]);
  press('Digit2'); assert.deepEqual(uses(), [], 'a held hourglass is not a cloak');
  press('Digit1'); assert.deepEqual(uses(), ['hourglass']);
  snapshot([['h', 'hourglass', false], ['c', 'cloak', true]]);
  press('Digit1'); assert.deepEqual(uses(), ['hourglass'], 'a held cloak is not an hourglass');
  press('Digit2'); assert.deepEqual(uses(), ['hourglass', 'cloak']);
  assert.deepEqual(sent.filter(m => m.t === 'use').at(-1), { t: 'use', item: 'cloak' });
  press('Numpad2'); assert.equal(uses().length, 3, 'numpad 2 works as well');
  press('Digit2', { repeat: true }); assert.equal(uses().length, 3, 'holding the key does not repeat');
  press('Digit2', { ctrlKey: true }); assert.equal(uses().length, 3, 'browser shortcuts are left alone');
  snapshot([['h', 'hourglass', false], ['c', 'cloak', true]], { pumpkin_cloaked: true, cloak_remaining_s: 4 });
  press('Digit2'); assert.equal(uses().length, 3, 'ignored while the cloak itself is running');
  snapshot([['h', 'hourglass', false], ['c', 'cloak', true]], { boo_frozen: true, freeze_remaining_s: 7 });
  press('Digit2'); assert.equal(uses().length, 4, 'a running hourglass does not block the independent cloak');
  receive({ t: 'st', s: 'paused', round: 'r', dur: 240, t0: 90, el: 5 });
  press('Digit2'); assert.equal(uses().length, 4, 'ignored while paused');
  receive({ t: 'st', s: 'run', round: 'r', dur: 240, t0: 90 });
  engine.spectator = true;
  press('Digit2'); assert.equal(uses().length, 4, 'spectators cannot use items');
  engine.spectator = false;
  receive({ t: 'st', s: 'over', round: 'r', dur: 240, t0: 90, el: 50 });
  press('Digit2'); assert.equal(uses().length, 4, 'ignored after the round ends');
  assert.equal(engine.mask, 0, 'the item keys never move the robot');
});

test('confirmed cloak use animates once, and only for the item whose own effect started', () => {
  const { engine, receive } = fixture();
  const items = (cloakHeld, cloaked = false, hourglassHeld = false, frozen = false) => receive({
    t: 'interactions', status: 'authoritative', round: 'r',
    items: [{ id: 'c', kind: 'cloak', collected: true, held: cloakHeld },
      { id: 'h', kind: 'hourglass', collected: true, held: hourglassHeld }],
    effects: { boo_frozen: frozen, pumpkin_cloaked: cloaked, cloak_remaining_s: cloaked ? 5 : 0 } });
  receive({ t: 'st', s: 'run', round: 'r', dur: 240 });
  receive({ t: 'interactions', status: 'authoritative', round: 'r', items: [
    { id: 'c', kind: 'cloak', collected: false, held: false }, { id: 'h', kind: 'hourglass', collected: false, held: false }] });
  items(true, false, true);
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, [
    { id: 1, type: 'ITEM_COLLECTED' }, { id: 2, type: 'ITEM_COLLECTED' }], 'both pickups animate');
  items(false, true, true);
  assert.equal(engine.snapshot().pumpkinAnimation.events.length, 3, 'using the cloak creates its own one-shot');
  items(false, true, true);
  assert.equal(engine.snapshot().pumpkinAnimation.events.length, 3, 'repeated effect snapshots never replay the use');
  items(false, true, false, true);
  assert.equal(engine.snapshot().pumpkinAnimation.events.length, 4, 'the hourglass use is a separate one-shot');
  items(false, false, false, false);
  assert.equal(engine.snapshot().pumpkinAnimation.events.length, 4, 'expiry is not a use');
});

test('picking up a cloak announces key 2 once, even while another item is already held', () => {
  const { engine, receive } = fixture();
  const snapshot = list => receive({ t: 'interactions', status: 'authoritative', round: 'r',
    items: list.map(([id, kind, held]) => ({ id, kind, collected: held, held })), effects: {} });
  snapshot([['c', 'cloak', true], ['h', 'hourglass', false]]);  // first snapshot after (re)connecting
  assert.equal(engine.toast, null);
  snapshot([['c', 'cloak', false], ['h', 'hourglass', false]]);
  snapshot([['c', 'cloak', true], ['h', 'hourglass', false]]);
  assert.match(engine.toast.text, /투명망토/);
  assert.match(engine.toast.text, /2번/);
  const n = engine.toast.n;
  snapshot([['c', 'cloak', true], ['h', 'hourglass', false]]);
  assert.equal(engine.toast.n, n, 'the same held state is not announced again');
  snapshot([['c', 'cloak', true], ['h', 'hourglass', true]]);
  assert.match(engine.toast.text, /모래시계/);
  assert.match(engine.toast.text, /1번/);
});

test('confirmed hourglass use animates once in either backend packet order, independently of pickup', () => {
  for (const stateFirst of [true, false]) {
    const { engine, receive } = fixture();
    const state = frozen => receive({ t: 'st', s: 'run', round: 'r', dur: 240, frozen });
    const items = (held, frozen = false, remaining = 10) => receive({ t: 'interactions', status: 'authoritative', round: 'r',
      items: [{ id: 'h', collected: true, held }], effects: { boo_frozen: frozen, freeze_remaining_s: frozen ? remaining : 0 } });
    state(false);
    receive({ t: 'interactions', status: 'authoritative', round: 'r', items: [{ id: 'h', collected: false, held: false }] });
    items(true);
    assert.deepEqual(engine.snapshot().pumpkinAnimation.events, [{ id: 1, type: 'ITEM_COLLECTED' }], 'pickup still animates');
    if (stateFirst) state(true); // Mock sends st before interactions; ROS sends it after.
    items(false, true);
    if (!stateFirst) state(true);
    assert.deepEqual(engine.snapshot().pumpkinAnimation.events, [
      { id: 1, type: 'ITEM_COLLECTED' }, { id: 2, type: 'ITEM_COLLECTED' },
    ], 'using an already-collected hourglass creates its own one-shot');
    items(false, true, 9);
    items(false, true, 8);
    items(false, false);
    assert.equal(engine.snapshot().pumpkinAnimation.events.length, 2, 'countdown and expiry never replay the use');
  }
});

test('hourglass use ignores snapshot baselines and inventory cleanup, while tracking each consumed item', () => {
  const { engine, receive } = fixture();
  const items = (heldIds, frozen, extra = {}) => receive({ t: 'interactions', status: 'authoritative', round: 'r',
    items: ['h1', 'h2'].map(id => ({ id, collected: true, held: heldIds.includes(id) })),
    effects: { boo_frozen: frozen }, ...extra });
  items(['h1', 'h2'], false);
  items(['h2'], true);
  items([], true); // Two confirmed uses remain distinct even if no unfrozen packet was observed between them.
  assert.equal(engine.snapshot().pumpkinAnimation.events.length, 2);
  items(['h1'], false, { round: 'new' });
  items([], false, { round: 'new' });
  assert.equal(engine.snapshot().pumpkinAnimation.events.length, 2, 'round-end inventory cleanup is not use');
  items(['h1'], false, { round: 'new' });
  items([], true, { round: 'newer' });
  assert.equal(engine.snapshot().pumpkinAnimation.events.length, 2, 'new-round active effects are only a baseline');
  items(['h1'], false);
  items(['h1'], false, { status: 'unlinked' });
  items([], true);
  assert.equal(engine.snapshot().pumpkinAnimation.events.length, 2, 'authoritative recovery does not replay prior use');
  items(['h1'], false);
  receive({ t: 'cds', ids: [] }); // Full reconnect snapshots reset the animation baseline.
  items([], true);
  items([], true);
  assert.deepEqual(engine.snapshot().pumpkinAnimation.events, [], 'joining during an active effect stays silent');
});

test('picking up an hourglass announces it once, but a reconnect snapshot stays silent', () => {
  const { engine, receive } = fixture();
  const snapshot = held => receive({ t: 'interactions', status: 'authoritative', round: 'r',
    items: [{ id: 'h', collected: held, held }], effects: { boo_frozen: false, freeze_remaining_s: 0 } });
  snapshot(true);  // first snapshot after (re)connecting: item was already held
  assert.equal(engine.toast, null);
  snapshot(false);
  snapshot(true);
  assert.match(engine.toast.text, /모래시계/);
  const n = engine.toast.n;
  snapshot(true);
  assert.equal(engine.toast.n, n, 'the same held state is not announced again');
});

test('interaction full snapshots preserve IDs, completed state and reconnect baseline without local decisions', () => {
  const { engine, receive } = fixture();
  const packet = { t: 'interactions', round: 'r', status: 'authoritative',
    treat: [{ id: 't1', stage: 3, completed: true }],
    webcams: [{ id: 'left', detected: false }, { id: 'right', detected: true }],
    items: [{ id: 'h1', collected: true }], effects: { boo_frozen: true, freeze_remaining_s: 8 } };
  receive(packet);
  assert.equal(engine.snapshot().interactions.initial, true);
  assert.deepEqual([...engine.treatDone], ['t1']);
  receive(packet); assert.equal(engine.snapshot().interactions.initial, false);
  assert.deepEqual(engine.snapshot().interactions.webcams, packet.webcams);
  engine.interactionSnapshotPending = true; receive(packet);
  assert.equal(engine.snapshot().interactions.initial, true);
  receive({ ...packet, round: 'new', treat: [], webcams: [], items: [] });
  assert.equal(engine.treatDone.size, 0);
});

test('candy and treat completion messages never unlock EXIT without the server gate state', () => {
  const { engine, receive } = fixture();
  engine.session = { time: 240, candies: [{ id: 'c1' }], treatZones: [{ id: 't1' }] };
  receive({ t: 'cds', ids: ['c1'] });
  assert.equal(engine.gateProgress(), 0);
  receive({ t: 'tz', id: 't1', n: 1 });
  assert.equal(engine.snapshot().treats.length, 1);
  const first = engine.treatHit.n;
  receive({ t: 'tz', id: 't1', n: 1 });
  assert.equal(engine.treatHit.n, first, 'duplicate legacy completion must not produce another edge');
  assert.equal(engine.gateProgress(), 0);
  receive({ t: 'gt', op: 100, dw: null, need: 0 });
  assert.equal(engine.gateProgress(), 1);
  receive({ t: 'tzs', ids: [] });
  assert.equal(engine.snapshot().treats.length, 0);
});

test('ROS interaction-first ordering still announces a new tz event once, while reconnect snapshots stay silent', () => {
  const { engine, receive } = fixture();
  receive({ t: 'tzs', ids: [] });
  receive({ t: 'interactions', status: 'authoritative', round: 'r', treat: [{ id: 't1', stage: 3, completed: true }] });
  receive({ t: 'tz', id: 't1', n: 1 });
  assert.equal(engine.treatHit.n, 1);
  assert.match(engine.toast.text, /트릿하우스/);
  receive({ t: 'tz', id: 't1', n: 1 });
  assert.equal(engine.treatHit.n, 1);
  receive({ t: 'tzs', ids: ['t1'] });
  receive({ t: 'tz', id: 't1', n: 1 });
  assert.equal(engine.treatHit.n, 1);
});

test('start readiness is unknown until the server reports it, then follows each sr message', () => {
  const { engine, receive } = fixture();
  assert.equal(engine.snapshot().notReady, undefined, 'no countdown before the server reports start_ready');
  receive({ t: 'sr', m: '아직 펌킨이 준비되지 않았습니다.' });
  assert.equal(engine.snapshot().notReady, '아직 펌킨이 준비되지 않았습니다.');
  receive({ t: 'sr', m: null });
  assert.equal(engine.snapshot().notReady, null);
});
