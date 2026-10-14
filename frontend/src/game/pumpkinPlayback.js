// 엔진의 펌킨 이벤트 기록을 한 번씩만 소비해 재생할 클립을 고른다. 게임 상태는 바꾸지 않는다.

import { PUMPKIN_EVENT } from './PumpkinAnimationController.js';

// Consume the engine's bounded event history exactly once. This layer only
// selects animation clips; it never changes game state or robot coordinates.
export function createPumpkinPlayback() {
  let controller = null, input = {}, game = {}, initialized = false;
  let cursor = 0, skippedCursor = 0, roundGeneration, visible = true, frozen = false;

  function moving(now) {
    return game.s === 'run' && input.moving === true
      && (input.movingUntil == null || now <= input.movingUntil);
  }

  function applyState(now) {
    if (!controller) return;
    controller.setPaused(frozen);
    controller.setMoving(moving(now));
    if (game.s === 'clear') controller.handleEvent(PUMPKIN_EVENT.CLEARED);
    if (game.s === 'over') controller.handleEvent(PUMPKIN_EVENT.FAILED);
  }

  function setState(value, nextGame, options = {}) {
    const next = value ?? {};
    const events = next.events ?? [];
    const roundChanged = initialized && game.round !== nextGame?.round;
    if (!initialized) {
      // Mounting/re-entering a view must not replay already collected objects.
      cursor = events.reduce((last, event) => Math.max(last, event.id), cursor);
      skippedCursor = cursor;
      roundGeneration = next.generation;
    } else if (roundChanged) {
      controller?.reset();
      // Servers send cds + new-round deltas before st. Retain those deltas
      // across the reset; old-round history is excluded by cds's generation.
      if (roundGeneration !== next.generation) cursor = skippedCursor;
      roundGeneration = next.generation;
    }
    initialized = true;
    input = next;
    game = nextGame ?? {};
    frozen = options.frozen === true;
    visible = options.visible !== false;
    applyState(options.now ?? performance.now());
    for (const event of events) {
      if (!Number.isFinite(event.id) || event.id <= cursor) continue;
      cursor = event.id;
      // Consume while loading, hidden or paused so returning to the map does
      // not play a backlog. Looping/result state is applied on load instead.
      if (!controller || !visible || frozen) { skippedCursor = cursor; continue; }
      if (event.type === 'ITEM_COLLECTED') controller.playItemCollected();
      else if (event.type === 'CANDY_COLLECTED' || event.type === 'HIT') {
        controller.handleEvent(PUMPKIN_EVENT[event.type]);
      }
    }
  }

  return {
    setState,
    attach(value) {
      controller = value;
      applyState(performance.now());
    },
    update(delta, now = performance.now()) {
      if (!controller) return;
      // Freshness is presentation-only: a silent pose stream stops walking.
      controller.setMoving(moving(now));
      controller.update(frozen ? 0 : delta);
    },
  };
}
