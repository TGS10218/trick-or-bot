// Display edges only. The server owns dwell time, stages, completion and rounds.
// A reconnect snapshot establishes a baseline; historical sounds never replay.
export function createTreatEventTracker() {
  let round, previous = new Map(), lastSnapshot;
  return {
    reset() { round = undefined; previous.clear(); lastSnapshot = undefined; },
    update(snapshot) {
      if (!snapshot || snapshot.status === 'unlinked' || snapshot === lastSnapshot) return [];
      lastSnapshot = snapshot;
      const baseline = snapshot.initial === true || round !== snapshot.round;
      if (baseline) previous = new Map();
      round = snapshot.round;
      const events = [];
      for (const item of snapshot.treat ?? []) {
        const stage = Math.max(0, Math.min(3, Math.trunc(item.stage ?? 0)));
        const before = previous.get(item.id) ?? 0;
        if (!baseline && stage > before) events.push({ id: item.id, stage,
          voice: stage === 3 ? 2 : 1, completed: item.completed === true && before < 3 });
        previous.set(item.id, Math.max(stage, before));
      }
      return events;
    },
  };
}
