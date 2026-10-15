// All reveal timings in milliseconds, relative to the preparation UI mounting.
export const READY_CARD_TIMING = Object.freeze({ leftDelay: 1000, rightDelay: 2000, flipDuration: 650 });

// Separate from game/countdown clocks. The active guard also rejects a callback
// that was already queued when cleanup ran (StrictMode, leaving, media change).
export function scheduleReadyCardReveal(onPhase, {
  schedule = setTimeout, cancel = clearTimeout, timing = READY_CARD_TIMING,
} = {}) {
  let active = true;
  const timers = [];
  for (const side of ['left', 'right']) {
    const delay = timing[`${side}Delay`];
    timers.push(schedule(() => { if (active) onPhase(side, 'flipping'); }, delay));
    timers.push(schedule(() => { if (active) onPhase(side, 'front'); }, delay + timing.flipDuration));
  }
  return () => { active = false; timers.forEach(cancel); };
}
