// 펌킨 GLB 의 애니메이션 클립(대기·걷기·획득·피격 등) 재생 컨트롤러. 이벤트 번호는 ROS GameEvent 와 별개다.

import { AnimationMixer, LoopOnce, LoopRepeat } from 'three';

// Animation-only IDs from the supplied asset package. These are NOT the ROS
// GameEvent enum: the WebSocket adapter maps received messages explicitly.
export const PUMPKIN_EVENT = Object.freeze({
  CANDY_COLLECTED: 0,
  HIT: 1,
  CLEARED: 2,
  FAILED: 3,
});

const CLIP_NAMES = Object.freeze([
  'IDLE', 'WALK', 'ITEM_COLLECTED', 'CANDY_COLLECTED',
  'HIT', 'CLEARED', 'FAILED',
]);
const ONCE = new Set(['ITEM_COLLECTED', 'CANDY_COLLECTED', 'HIT']);
const EVENT_CLIPS = ['CANDY_COLLECTED', 'HIT', 'CLEARED', 'FAILED'];

/** One controller per loaded/cloned model; it owns its AnimationMixer. */
export class PumpkinAnimationController {
  constructor(gltf, { fadeSeconds = 0.14 } = {}) {
    if (!gltf?.scene || !Array.isArray(gltf.animations)) {
      throw new TypeError('Pass the GLTFLoader result containing scene and animations.');
    }
    if (!Number.isFinite(fadeSeconds) || fadeSeconds < 0) {
      throw new RangeError('fadeSeconds must be a finite, nonnegative number.');
    }
    for (const name of CLIP_NAMES) {
      const matches = gltf.animations.filter(clip => clip.name === name);
      if (matches.length !== 1) throw new Error(`Expected exactly one ${name} clip; found ${matches.length}.`);
      if (!Number.isFinite(matches[0].duration) || matches[0].duration <= 0) {
        throw new Error(`Pumpkin animation ${name} must have a positive, finite duration.`);
      }
    }
    this.root = gltf.scene;
    this.mixer = new AnimationMixer(this.root);
    this.fadeSeconds = fadeSeconds;
    this.actions = new Map();
    this._weights = new Map();
    this._blend = null;
    this._moving = false;
    this._terminal = null;
    this._current = null;
    this._resume = null;
    this._disposed = false;
    this._paused = false;

    for (const name of CLIP_NAMES) {
      const clip = gltf.animations.find(item => item.name === name);
      const action = this.mixer.clipAction(clip);
      action.setLoop(ONCE.has(name) ? LoopOnce : LoopRepeat, Infinity);
      action.clampWhenFinished = ONCE.has(name);
      this.actions.set(name, action);
    }
    // One listener for the controller lifetime. Finished events from fading,
    // interrupted clips are ignored; no per-event callbacks accumulate.
    this._onFinished = event => {
      if (!this._terminal && ONCE.has(this._current)
        && event.action === this.actions.get(this._current)) {
        this._resume = this._current;
      }
    };
    this.mixer.addEventListener('finished', this._onFinished);
    this._play('IDLE', true, 0);
    this.mixer.update(0);
  }

  get currentClip() { return this._current; }
  get terminalState() { return this._terminal; }

  setPaused(paused) {
    this._assertAlive();
    this._paused = Boolean(paused);
  }

  setMoving(moving) {
    this._assertAlive();
    this._moving = Boolean(moving);
    if (!this._terminal && !ONCE.has(this._current)) {
      this._play(this._moving ? 'WALK' : 'IDLE');
    }
  }

  playItemCollected() {
    this._assertAlive();
    if (this._terminal || this._current === 'HIT') return false;
    this._play('ITEM_COLLECTED', true);
    return true;
  }

  /** Call once for each NEW game event, never once per render frame. */
  handleEvent(eventKind) {
    this._assertAlive();
    if (!Number.isInteger(eventKind) || eventKind < 0 || eventKind > 3) return false;
    if (this._terminal) return false;
    const name = EVENT_CLIPS[eventKind];
    if (name === 'CANDY_COLLECTED' && this._current === 'HIT') return false;
    if (name === 'CLEARED' || name === 'FAILED') this._terminal = name;
    // HIT interrupts either pickup; a fresh HIT can restart HIT.
    this._play(name, true);
    return true;
  }

  /** Begin a new round. Terminal clips stay locked until this is called. */
  reset({ moving = false } = {}) {
    this._assertAlive();
    this._terminal = null;
    this._moving = Boolean(moving);
    // A new round must not inherit a fading result face, tears or action time.
    this.mixer.stopAllAction();
    this._weights.clear();
    this._blend = null;
    this._play(this._moving ? 'WALK' : 'IDLE', true, 0);
    this.mixer.update(0);
  }

  /** deltaSeconds is elapsed time in SECONDS. Call exactly once per frame. */
  update(deltaSeconds) {
    this._assertAlive();
    if (!Number.isFinite(deltaSeconds) || deltaSeconds < 0) {
      throw new RangeError('deltaSeconds must be a finite, nonnegative number.');
    }
    if (this._paused) return;
    if (this._blend) {
      const blend = this._blend;
      blend.elapsed += deltaSeconds;
      const t = blend.duration === 0 ? 1 : Math.min(1, blend.elapsed / blend.duration);
      for (const [name, from] of blend.from) {
        const target = name === this._current ? 1 : 0;
        const weight = from + (target - from) * t;
        this._weights.set(name, weight);
        this.actions.get(name).setEffectiveWeight(weight);
      }
      if (t === 1) {
        for (const name of this._weights.keys()) {
          if (name !== this._current) {
            this.actions.get(name).stop();
            this._weights.delete(name);
          }
        }
        this._blend = null;
      }
    }
    this.mixer.update(deltaSeconds);
    // Defer transitions until mixer.update finishes iterating its actions.
    if (this._resume === this._current && !this._terminal) {
      this._play(this._moving ? 'WALK' : 'IDLE');
    }
    this._resume = null;
  }

  _play(name, restart = false, duration = this.fadeSeconds) {
    if (name === this._current && !restart) return;
    this._resume = null;
    const next = this.actions.get(name);
    const oldWeight = this._weights.get(name) ?? 0;
    next.reset().setEffectiveTimeScale(1).setEffectiveWeight(oldWeight).play();
    this._weights.set(name, oldWeight);
    this._current = name;
    // Blend from the ACTUAL current weights, including interrupted blends.
    // This avoids jumps caused by restarting an old fade at full weight.
    this._blend = { from: new Map(this._weights), elapsed: 0, duration };
    if (duration === 0) {
      for (const oldName of this._weights.keys()) {
        if (oldName !== name) this.actions.get(oldName).stop();
      }
      this._weights = new Map([[name, 1]]);
      next.setEffectiveWeight(1);
      this._blend = null;
    }
  }

  dispose() {
    if (this._disposed) return;
    this.mixer.removeEventListener('finished', this._onFinished);
    this.mixer.stopAllAction();
    this.mixer.uncacheRoot(this.root);
    this._weights.clear();
    this._blend = null;
    this._disposed = true;
  }

  _assertAlive() {
    if (this._disposed) throw new Error('PumpkinAnimationController has been disposed.');
  }
}
