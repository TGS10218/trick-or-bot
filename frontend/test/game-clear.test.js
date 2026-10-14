import assert from 'node:assert/strict';
import test from 'node:test';
import { createGameClearTracker } from '../src/game/gameClear.js';

// The engine imports canvas-backed artwork; no renderer is needed for server-state tests.
const context = new Proxy({}, {
  get(target, key) { return target[key] ?? (() => ({ addColorStop() {} })); },
});
globalThis.document = {
  createElement: () => ({ getContext: () => context }),
  removeEventListener() {},
};
const { GameEngine } = await import('../src/game/engine.js');

test('one live authoritative clear produces one stable presentation for a running or paused round', () => {
  for (const state of ['run', 'paused']) {
    const tracker = createGameClearTracker();
    const running = tracker.observe({ s: state, round: 'r1' }, { initial: true, now: 100 });
    assert.equal(running.cleared, false);
    const clear = tracker.observe({ s: 'clear', round: 'r1' }, { now: 250 });
    assert.equal(clear.round, 'r1');
    assert.equal(clear.cleared, true);
    assert.equal(clear.startedAt, 250);
    assert.strictEqual(tracker.observe({ s: 'clear', round: 'r1' }, { now: 900 }), clear,
      'repeated state or equivalent clear notification must not restart the effect');
    assert.strictEqual(tracker.observe({ s: 'clear', round: 'r1' }, { now: 3000 }), clear);
  }
});

test('an already completed round settles on initial/reconnect snapshots without a new celebration', () => {
  const tracker = createGameClearTracker();
  const restored = tracker.observe({ s: 'clear', round: 'finished' }, { initial: true, now: 100 });
  assert.equal(restored.cleared, true);
  assert.equal(restored.startedAt, null);
  assert.strictEqual(tracker.observe({ s: 'clear', round: 'finished' }, { now: 200 }), restored);

  tracker.observe({ s: 'run', round: 'new' }, { now: 300 });
  assert.equal(tracker.observe({ s: 'clear', round: 'new' }, { now: 400 }).startedAt, 400);
  const reconnect = tracker.observe({ s: 'clear', round: 'new' }, { initial: true, now: 500 });
  assert.equal(reconnect.cleared, true);
  assert.equal(reconnect.startedAt, null, 'recovery during the effect settles the completed exit');
  assert.strictEqual(tracker.observe({ s: 'clear', round: 'new' }, { now: 600 }), reconnect);
});

test('failure, timeout and ordinary terminal states cannot become a live clear celebration', () => {
  for (const reason of ['caught', 'timeout', null]) {
    const tracker = createGameClearTracker();
    tracker.observe({ s: 'run', round: 'r' }, { now: 100 });
    const terminal = tracker.observe({ s: 'over', r: reason, round: 'r' }, { now: 200 });
    assert.equal(terminal.cleared, false, `over/${reason} itself does not clear`);
    const lateClear = tracker.observe({ s: 'clear', round: 'r' }, { now: 300 });
    assert.equal(lateClear.cleared, false, `over/${reason} remains a failed terminal result`);
    assert.equal(lateClear.startedAt, null, `over/${reason} cannot later animate a stale clear`);
  }
});

test('a clear with no observed running round is restored rather than inferred as a live transition', () => {
  const tracker = createGameClearTracker();
  const clear = tracker.observe({ s: 'clear', round: 'unseen' }, { now: 100 });
  assert.equal(clear.cleared, true);
  assert.equal(clear.startedAt, null);
  tracker.observe({ s: 'run', round: 'different' }, { now: 200 });
  assert.equal(tracker.observe({ s: 'clear', round: 'unseen' }, { now: 300 }).startedAt, null,
    'a running state from another round cannot authorize this clear');
});

test('new rounds reset presentation and allow their own single live clear', () => {
  const tracker = createGameClearTracker();
  tracker.observe({ s: 'run', round: 'first' }, { now: 100 });
  const first = tracker.observe({ s: 'clear', round: 'first' }, { now: 200 });
  const next = tracker.observe({ s: 'run', round: 'second' }, { now: 300 });
  assert.equal(next.cleared, false);
  assert.equal(next.startedAt, null);
  assert.notStrictEqual(next, first);
  const second = tracker.observe({ s: 'clear', round: 'second' }, { now: 400 });
  assert.equal(second.startedAt, 400);
  assert.strictEqual(tracker.observe({ s: 'clear', round: 'second' }, { now: 500 }), second);
});

test('a transition at clock zero remains a live clear instead of a missing timestamp', () => {
  const tracker = createGameClearTracker();
  tracker.observe({ s: 'run', round: 'r' }, { initial: true, now: 0 });
  const clear = tracker.observe({ s: 'clear', round: 'r' }, { now: 0 });
  assert.equal(clear.startedAt, 0);
  assert.strictEqual(tracker.observe({ s: 'clear', round: 'r' }, { now: 100 }), clear);
});

function engineFixture() {
  const engine = new GameEngine({ lv: 1, video: { getContext: () => context }, minimap: {}, onChange() {} });
  engine.drawMinimap = () => {};
  return { engine, receive: message => engine.onGameMessage(JSON.stringify(message)) };
}

test('engine connects exit presentation only to server state while preserving existing clear result and timing', t => {
  t.mock.method(performance, 'now', () => 1000);
  const { engine, receive } = engineFixture();
  engine.serverNow = () => 100;
  receive({ t: 'st', s: 'run', round: 'r', lv: 1, t0: 95, dur: 20 });
  receive({ t: 'gt', op: 90, dw: 10, need: 0 });
  receive({ t: 'p', a: [0, 0, 0] });
  assert.equal(engine.snapshot().exitClear.cleared, false, 'open exit and nearby pose do not infer clear');
  receive({ t: 'st', s: 'clear', round: 'other', lv: 2, el: 5, dur: 20 });
  assert.equal(engine.snapshot().exitClear.cleared, false, 'another level cannot clear this scene');
  receive({ t: 'st', s: 'clear', round: 'r', lv: 1, t0: 95, dur: 20, el: 5, r: { score: 12 } });
  const presentation = engine.snapshot().exitClear;
  assert.equal(presentation.startedAt, 1000);
  assert.equal(engine.game.s, 'clear');
  assert.deepEqual(engine.game.r, { score: 12 });
  assert.equal(engine.remainingSec(), 15, 'visual effects do not delay or rewrite server results');
  receive({ t: 'st', s: 'clear', round: 'r', lv: 1, t0: 95, dur: 20, el: 5 });
  assert.strictEqual(engine.snapshot().exitClear, presentation);
});

test('batched ready/run/clear packets retain the engine transition even before the view reads a snapshot', t => {
  t.mock.method(performance, 'now', () => 500);
  const { engine, receive } = engineFixture();
  receive({ t: 'st', s: 'ready', round: 'old', lv: 1, dur: 20 });
  receive({ t: 'st', s: 'run', round: 'new', lv: 1, dur: 20 });
  receive({ t: 'st', s: 'clear', round: 'new', lv: 1, dur: 20 });
  assert.deepEqual(engine.snapshot().exitClear, { round: 'new', cleared: true, startedAt: 500 });
});

function socketsFixture(t) {
  const sockets = [];
  class Socket {
    static OPEN = 1;
    constructor() { this.readyState = 0; sockets.push(this); }
    send() {}
    close() { this.readyState = 3; this.onclose?.(); }
  }
  for (const [name, value] of Object.entries({
    WebSocket: Socket, location: { protocol: 'http:', host: 'fixture.invalid' }, removeEventListener() {},
  })) {
    const before = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { configurable: true, writable: true, value });
    t.after(() => before ? Object.defineProperty(globalThis, name, before) : delete globalThis[name]);
  }
  t.mock.method(globalThis, 'fetch', async () => ({}));
  const reconnects = [];
  t.mock.method(globalThis, 'setTimeout', callback => { reconnects.push(callback); return reconnects.length; });
  t.mock.method(globalThis, 'clearTimeout', () => {});
  return { sockets, reconnects };
}

test('first state on a new socket restores clear, and a later live round still celebrates once', t => {
  const { sockets, reconnects } = socketsFixture(t);
  const { engine } = engineFixture();
  const send = (socket, message) => socket.onmessage({ data: JSON.stringify(message) });
  const open = socket => { socket.readyState = 1; socket.onopen(); };
  engine.connectGame(); open(sockets[0]);
  send(sockets[0], { t: 'st', s: 'run', round: 'r1', lv: 1, dur: 20 });
  send(sockets[0], { t: 'st', s: 'clear', round: 'r1', lv: 1, dur: 20 });
  assert.equal(typeof engine.snapshot().exitClear.startedAt, 'number');
  const oldSocket = sockets[0]; oldSocket.close();
  reconnects[0](); open(sockets[1]);
  send(sockets[1], { t: 'st', s: 'clear', round: 'foreign', lv: 2, dur: 20 });
  send(sockets[1], { t: 'st', s: 'clear', round: 'r1', lv: 1, dur: 20 });
  const restored = engine.snapshot().exitClear;
  assert.equal(restored.cleared, true);
  assert.equal(restored.startedAt, null, 'first matching state after reconnect is historical');
  send(oldSocket, { t: 'st', s: 'run', round: 'obsolete', lv: 1, dur: 20 });
  assert.strictEqual(engine.snapshot().exitClear, restored, 'obsolete socket callbacks are ignored');
  send(sockets[1], { t: 'st', s: 'run', round: 'r2', lv: 1, dur: 20 });
  assert.equal(engine.snapshot().exitClear.cleared, false);
  send(sockets[1], { t: 'st', s: 'clear', round: 'r2', lv: 1, dur: 20 });
  assert.equal(typeof engine.snapshot().exitClear.startedAt, 'number');
  engine.destroy();
});

test('a fresh engine receiving only an ended round applies completed appearance without celebrating', t => {
  t.mock.method(globalThis, 'fetch', async () => ({}));
  const { engine, receive } = engineFixture();
  receive({ t: 'st', s: 'clear', round: 'old', lv: 1, dur: 20 });
  assert.equal(engine.snapshot().exitClear.cleared, true);
  assert.equal(engine.snapshot().exitClear.startedAt, null);
  receive({ t: 'st', s: 'clear', round: 'old', lv: 1, dur: 20 });
  assert.equal(engine.snapshot().exitClear.startedAt, null);
});
