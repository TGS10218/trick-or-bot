// 목적: 리더보드 리플레이(서버가 준 판 기록)를 재생하는 순수 로직. 화면·소리·네트워크와 무관하다.
// 재생 화면은 프레임마다 advance(실제 경과 ms)를 부르고 snapshot()을 그린다. 소리는 advance가 돌려준 사건으로 낸다.
// 시각 t는 판 기록의 진행 시계 [ms]다 (일시정지만 빠진 시간). 부우 위치는 기록에 있어도 booOnMap이 켜져야 내보낸다
// (두 지도의 실물 정렬을 확인하기 전에는 지도 위에 부우를 그리지 않는다).

export const SPEEDS = [5, 10];      // 화면이 고를 수 있는 배속. 판이 길어서 1배속은 너무 느리다 (엔진 자체는 양수면 어떤 배속도 받고, 1배속으로 시작한다)
export const DEFAULT_SPEED = 5;     // 화면이 열릴 때의 배속 (화면이 엔진에 setSpeed로 알려 준다)
export const JUMP_BACK_MS = 2000;   // 사건 점을 누르면 그 사건 2초 전으로 건너뛴다 (장면을 보고 사건을 맞이하도록)
export const MAX_FRAME_MS = 250;    // 한 번에 흘려보낼 실제 시간의 상한. 탭이 멈췄다 돌아와도 건너뛰거나 소리가 몰리지 않는다
export const SOUND_MAX_SPEED = 2;   // 이 배속을 넘으면 효과음용 사건 목록(sounds)을 비운다

const TWO_PI = 2 * Math.PI;

function shortestAngle(angle) {
  return ((angle + Math.PI) % TWO_PI + TWO_PI) % TWO_PI - Math.PI;
}

/** 오름차순 배열에서 value(get(item))보다 작거나(strict) 같은(inclusive) 항목 수 */
function countBefore(items, value, get, inclusive) {
  let low = 0;
  let high = items.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    const v = get(mid);
    if (inclusive ? v <= value : v < value) low = mid + 1;
    else high = mid;
  }
  return low;
}

function createTrack(points, gaps) {
  const gapFrom = gaps.map(gap => gap[0]);
  const lastIndexAtOrBefore = t => countBefore(points, t, i => points[i][0], true) - 1;

  function inGap(t) {                                   // from < t < to (끝점에서는 이미 위치가 있다)
    const index = countBefore(gaps, t, i => gapFrom[i], false) - 1;
    return index >= 0 && t < gaps[index][1];
  }

  /** t의 자세 {x, y, yaw} 또는 null, 그리고 위치 없음 구간 안인지. 구간 안에서는 마지막 위치를 유지한다 */
  function sample(t) {
    if (points.length === 0) return { pose: null, gap: true };
    const gap = inGap(t);
    const index = lastIndexAtOrBefore(t);
    if (index < 0) return { pose: toPose(points[0]), gap };
    const from = points[index];
    if (gap || index === points.length - 1 || from[0] === t) return { pose: toPose(from), gap };
    const to = points[index + 1];
    const f = to[0] === from[0] ? 0 : (t - from[0]) / (to[0] - from[0]);
    return {
      pose: { x: from[1] + (to[1] - from[1]) * f, y: from[2] + (to[2] - from[2]) * f,
        yaw: shortestAngle(from[3] + shortestAngle(to[3] - from[3]) * f) },
      gap,
    };
  }

  return { sample };
}

function toPose(point) {
  return { x: point[1], y: point[2], yaw: point[3] };
}

/**
 * 판 기록 문서(GET /api/replays/{id}의 본문)를 받아 재생 상태기계를 만든다. 문서는 바꾸지 않는다.
 * @param {object} doc  {meta, tracks, gaps, sg, events}
 * @param {{booOnMap?: boolean}} options
 */
export function createReplayEngine(doc, { booOnMap = false } = {}) {
  if (!doc || typeof doc !== 'object' || !doc.meta || !doc.tracks || !Array.isArray(doc.events)) {
    throw new TypeError('Replay document needs meta, tracks and events');
  }
  const duration = doc.meta.duration_ms;
  if (!Number.isFinite(duration) || duration < 0) throw new TypeError('Replay duration must be finite and non-negative');

  const events = doc.events;
  const tracks = {
    pumpkin: createTrack(doc.tracks.pumpkin ?? [], doc.gaps?.pumpkin ?? []),
    boo: createTrack(doc.tracks.boo ?? [], doc.gaps?.boo ?? []),
  };
  const gauge = doc.sg ?? [];
  const byKind = kind => events.filter(event => event.kind === kind);
  const booStates = byKind('BOO_STATE');
  const itemUses = byKind('ITEM_USE');
  const candies = byKind('CANDY');
  const treats = byKind('TREAT');
  const hits = byKind('HIT');
  const pickups = byKind('ITEM_PICKUP');
  const startState = booStates[0]?.from ?? 'patrol';

  const state = { t: 0, playing: false, speed: 1, ended: false, cursor: 0 };

  const passed = (list, t) => countBefore(list, t, i => list[i].t, true);   // t 이하(포함)의 사건 수

  function gaugeAt(t) {
    if (gauge.length === 0) return 0;
    const index = countBefore(gauge, t, i => gauge[i][0], true) - 1;
    if (index < 0) return gauge[0][1];
    if (index === gauge.length - 1) return gauge[index][1];
    const [t0, v0] = gauge[index];
    const [t1, v1] = gauge[index + 1];
    return t1 === t0 ? v0 : v0 + (v1 - v0) * ((t - t0) / (t1 - t0));
  }

  function booStateAt(t) {
    const count = passed(booStates, t);
    return count === 0 ? startState : booStates[count - 1].to;
  }

  function active(kind, t) {
    return itemUses.some(use => use.item_kind === kind && use.t <= t && t < use.t + use.duration_s * 1000);
  }

  /** 상태를 바꾸지 않고 시각 t의 모습을 계산한다 */
  function snapshotAt(t) {
    const pumpkin = tracks.pumpkin.sample(t);
    const boo = tracks.boo.sample(t);
    return {
      t, duration, playing: state.playing, speed: state.speed, ended: state.ended,
      pumpkin: pumpkin.pose,
      boo: booOnMap ? boo.pose : null,
      gap: { pumpkin: pumpkin.gap, boo: boo.gap },
      bs: booStateAt(t),
      sg: gaugeAt(t),
      frozen: active('hourglass', t),
      cloaked: active('cloak', t),
      progress: {
        candies: candies.slice(0, passed(candies, t)).map(event => event.candy_id),
        treats: treats.slice(0, passed(treats, t)).map(event => event.id),
        items: pickups.slice(0, passed(pickups, t)).map(event => event.item_id),
        hits: passed(hits, t),
      },
    };
  }

  function seek(ms) {
    if (!Number.isFinite(ms)) throw new TypeError('Replay seek time must be finite');
    state.t = Math.min(duration, Math.max(0, ms));
    state.cursor = countBefore(events, state.t, i => events[i].t, false);   // 지금 시각의 사건은 아직 지나지 않았다
    state.ended = duration > 0 && state.t >= duration;
    if (state.ended) state.playing = false;
    return state.t;
  }

  function play() {
    if (state.ended) seek(0);                        // 끝난 뒤의 재생은 처음부터
    state.playing = true;
  }

  function pause() {
    state.playing = false;
  }

  function setSpeed(speed) {
    if (!(Number.isFinite(speed) && speed > 0)) throw new RangeError('Replay speed must be a positive number');
    state.speed = speed;
  }

  /** 사건 점으로 건너뛴다: 그 사건 JUMP_BACK_MS 전(0 미만은 0). 건너뛰기로는 사건이 울리지 않는다 */
  function jumpToEvent(index) {
    if (!Number.isInteger(index) || index < 0 || index >= events.length) {
      throw new RangeError('Replay event index is out of range');
    }
    return seek(Math.max(0, events[index].t - JUMP_BACK_MS));
  }

  /**
   * 실제 경과 시간 dtMs만큼 재생을 진행한다. 재생 중이 아니거나 dt가 유효하지 않으면 아무것도 하지 않는다.
   * crossed: 이번에 지나간 사건 전부(순서대로, 한 번씩만). sounds: 효과음을 낼 사건 (배속이 SOUND_MAX_SPEED를 넘으면 빈 목록).
   */
  function advance(dtMs) {
    const result = { crossed: [], sounds: [] };
    if (!state.playing || state.ended || !Number.isFinite(dtMs) || dtMs <= 0) return result;
    state.t = Math.min(duration, state.t + Math.min(dtMs, MAX_FRAME_MS) * state.speed);
    while (state.cursor < events.length && events[state.cursor].t <= state.t) {
      result.crossed.push({ ...events[state.cursor], index: state.cursor });
      state.cursor++;
    }
    if (state.speed <= SOUND_MAX_SPEED) result.sounds = result.crossed;
    if (state.t >= duration) {
      state.ended = true;
      state.playing = false;
    }
    return result;
  }

  /** 타임라인 막대용: 사건 점의 위치(0~1)와 부우 상태 구간 */
  const markers = events.map((event, index) => ({
    index, t: event.t, kind: event.kind, ratio: duration > 0 ? Math.min(1, Math.max(0, event.t / duration)) : 0,
  }));
  const segments = [];
  let from = 0;
  let current = startState;
  for (const change of booStates) {
    if (change.t > from) segments.push({ from, to: change.t, state: current });
    from = Math.max(from, change.t);
    current = change.to;
  }
  segments.push({ from, to: Math.max(from, duration), state: current });

  return {
    meta: doc.meta, markers, segments, gauge,
    snapshot: () => snapshotAt(state.t), snapshotAt,
    play, pause, toggle: () => (state.playing ? pause() : play()), setSpeed, seek, jumpToEvent, advance,
  };
}
