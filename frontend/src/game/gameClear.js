// Presentation only. The WebSocket's authoritative st packet is the sole
// confirmation source; exit readiness and Pumpkin's pose never enter here.
export function createGameClearTracker() {
  let initialized = false, phase, presentation;
  return {
    observe(game, { initial = false, now = performance.now() } = {}) {
      const roundChanged = !initialized || presentation.round !== game.round;
      if (roundChanged) {
        presentation = { round: game.round, cleared: false, startedAt: null };
        phase = undefined;
      }
      initialized = true;
      if (game.s === 'clear' && phase !== 'over') {
        if (initial) {
          // A recovered result is already complete, including a clear that
          // happened while disconnected. Never replay its transient particles.
          presentation = { round: game.round, cleared: true, startedAt: null };
        } else if (!presentation.cleared && phase !== 'over') {
          const live = !roundChanged && (phase === 'run' || phase === 'paused');
          presentation = { round: game.round, cleared: true, startedAt: live ? now : null };
        }
      }
      // Keep a terminal result latched through redundant packets in this round.
      if (phase !== 'over' && phase !== 'clear') phase = game.s;
      return presentation;
    },
  };
}
