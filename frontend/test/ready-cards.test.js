import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { READY_CARD_CONTENT, READY_CARD_FRAMES, readyCardAssets } from '../src/game/readyCardData.js';
import { READY_CARD_TIMING, scheduleReadyCardReveal } from '../src/game/readyCardReveal.js';

function clock() {
  let now = 0, nextId = 0;
  const pending = new Map(), phases = [];
  const options = {
    schedule(callback, ms) { const id = ++nextId; pending.set(id, { callback, at: now + ms }); return id; },
    cancel(id) { pending.delete(id); },
  };
  const start = () => scheduleReadyCardReveal((side, phase) => phases.push([now, side, phase]), options);
  const advance = until => {
    for (;;) {
      const next = [...pending].filter(([, entry]) => entry.at <= until).sort((a, b) => a[1].at - b[1].at)[0];
      if (!next) break;
      const [id, entry] = next; pending.delete(id); now = entry.at; entry.callback();
    }
    now = until;
  };
  return { pending, phases, start, advance };
}

test('both reveal delays are measured from entry, and each flip completes after 650ms', () => {
  const timer = clock();
  timer.start(); timer.advance(999);
  assert.deepEqual(timer.phases, []);
  timer.advance(1000);
  assert.deepEqual(timer.phases, [[1000, 'left', 'flipping']]);
  timer.advance(1999);
  assert.deepEqual(timer.phases.at(-1), [1650, 'left', 'front']);
  timer.advance(2000);
  assert.deepEqual(timer.phases.at(-1), [2000, 'right', 'flipping']);
  timer.advance(2650); timer.advance(100000);
  assert.deepEqual(timer.phases, [[1000, 'left', 'flipping'], [1650, 'left', 'front'], [2000, 'right', 'flipping'], [2650, 'right', 'front']]);
  assert.equal(timer.pending.size, 0, 'there is no auto reverse or repeating reveal');
  assert.deepEqual(READY_CARD_TIMING, { leftDelay: 1000, rightDelay: 2000, flipDuration: 650 });
});

test('leaving preparation before or during a flip cancels every pending callback', () => {
  for (const leaveAt of [0, 500, 1000, 1300, 1900, 2100]) {
    const timer = clock(), stop = timer.start();
    timer.advance(leaveAt);
    const beforeLeave = [...timer.phases];
    stop(); stop(); timer.advance(100000);
    assert.deepEqual(timer.phases, beforeLeave);
    assert.equal(timer.pending.size, 0);
  }
});

test('already queued callbacks from a disposed entry cannot change a new entry', () => {
  const timer = clock(), dispose = timer.start();
  const queued = [...timer.pending.values()].map(entry => entry.callback);
  dispose(); timer.start();
  queued.forEach(callback => callback());
  assert.deepEqual(timer.phases, [], 'StrictMode cleanup and motion changes invalidate stale work');
  timer.advance(1000);
  assert.deepEqual(timer.phases, [[1000, 'left', 'flipping']]);
});

test('every level maps its own two originals and every referenced PNG is packaged for production', async () => {
  const originals = new Set();
  for (let level = 1; level <= 5; level++) {
    const cards = READY_CARD_CONTENT[level];
    assert.deepEqual(cards.map(card => card.side), ['left', 'right']);
    for (const [index, card] of cards.entries()) {
      assert.ok(card.illustrationSrc.endsWith(`/lv${level}_card${index + 1}.png`));
      assert.ok(card.title && card.body && card.illustrationAlt);
    }
    const assets = readyCardAssets(level);
    assert.equal(assets.length, 6);
    assets.forEach(src => originals.add(src));
  }
  assert.equal(originals.size, 14);
  assert.deepEqual(readyCardAssets(0), [], 'unknown levels never reuse another level picture');
  for (const src of originals) {
    const png = await readFile(new URL(`../public${src}`, import.meta.url));
    assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a', src);
    const [width, height] = src.includes('lv') ? [1448, 1086]
      : src.endsWith('/cardframe2.png') ? [1084, 1451] : [1086, 1448];
    assert.equal(png.readUInt32BE(16), width, src);
    assert.equal(png.readUInt32BE(20), height, src);
  }
});

test('each frame keeps normalized content areas below its own crest and divider', () => {
  assert.ok(READY_CARD_FRAMES.left.frontFrameSrc.endsWith('/cardframe1.png'));
  assert.ok(READY_CARD_FRAMES.right.frontFrameSrc.endsWith('/cardframe2.png'));
  for (const [side, frame] of Object.entries(READY_CARD_FRAMES)) {
    assert.ok(frame.backSrc.endsWith(`/${side}_card_back_common.png`));
    for (const rect of [frame.illustrationArea, frame.textArea]) {
      assert.ok(rect.x > 0 && rect.y > 0 && rect.width > 0 && rect.height > 0);
      assert.ok(rect.x + rect.width < 1 && rect.y + rect.height < 1);
    }
    assert.ok(frame.illustrationArea.y + frame.illustrationArea.height < frame.textArea.y);
    assert.ok(frame.textArea.y > .64 && frame.textArea.y + frame.textArea.height < .85);
  }
  assert.notDeepEqual(READY_CARD_FRAMES.left.illustrationArea, READY_CARD_FRAMES.right.illustrationArea);
});
