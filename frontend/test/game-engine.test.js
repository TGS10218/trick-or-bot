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
  press('Numpad1'); assert.equal(uses(), 2, 'numpad 1 works as well');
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
