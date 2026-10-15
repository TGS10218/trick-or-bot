// 리플레이 화면이 쓰는 순수 도우미: 리더보드 버튼 상태, 사건 라벨·색·효과음, 시간 표시, 지도 좌표 변환, 게이지 그래프.
// 화면(React)·소리·네트워크와 무관해서 node --test로 검사한다. 재생 상태기계는 replayEngine.js에 있다.

// 두 지도(부우·펌킨)의 실물 정렬을 확인하기 전에는 부우 위치·길을 기본으로 숨긴다(화면의 버튼으로 켤 수 있다). 확인되면 true로 바꾼다.
export const BOO_ON_MAP = false;
// 부우 길의 색. 펌킨 길(주황)·사탕(노랑)·트릿존(초록)·탈출문(분홍)·벽(보라)과 겹치지 않는 하늘색 단색이다.
export const BOO_TRAIL_COLOR = '#4fd8ff';

// 리더보드 줄의 "보기" 버튼. 버튼은 항상 그리고, 열 수 없으면 비활성으로 두며 이유(note)를 버튼 옆에 적는다.
// 서버가 replay 상태를 주지 않으면(옛 서버) "미지원"이다.
const ACTIONS = {
  ready: { enabled: true, label: '▶ 보기', note: '', title: '이 판을 다시 보기' },
  none: { enabled: false, label: '보기', note: '리플레이 없음', title: '이 기록에는 리플레이가 없습니다' },
  missing: { enabled: false, label: '보기', note: '파일 분실', title: '리플레이 파일을 찾을 수 없습니다' },
  legacy: { enabled: false, label: '보기', note: '옛 버전', title: '옛 버전이라 열 수 없습니다' },
};
const UNSUPPORTED = { enabled: false, label: '보기', note: '미지원', title: '이 서버는 리플레이를 지원하지 않습니다' };
export function replayAction(row) {
  return ACTIONS[row?.replay] ?? UNSUPPORTED;
}

const BOO_STATES = {
  patrol: { label: '순찰', color: '#4f7fc1' },
  suspect: { label: '의심', color: '#e0b030' },
  chase: { label: '추적', color: '#e04848' },
  search: { label: '수색', color: '#9a68dc' },
  return: { label: '복귀', color: '#59b58a' },
};
export const booStateInfo = state => BOO_STATES[state] ?? { label: String(state), color: '#8c8c9a' };

export const EVENT_INFO = {
  CANDY: { label: '사탕', color: '#ffb84a' },
  HIT: { label: '피격', color: '#ff5a5a' },
  TREAT: { label: '트릿존 완료', color: '#7fd96b' },
  BOO_STATE: { label: '부우 상태', color: '#c090ff' },
  ITEM_PICKUP: { label: '아이템 획득', color: '#6fd0ff' },
  ITEM_USE: { label: '아이템 사용', color: '#4aa8ff' },
  PAUSE: { label: '일시정지', color: '#9a9aa8' },
  RESUME: { label: '재개', color: '#9a9aa8' },
};
const ITEM_NAMES = { hourglass: '모래시계', cloak: '투명망토' };

/** 타임라인 점의 설명 (툴팁·접근성 이름). 시각을 함께 적는다 */
export function eventLabel(event) {
  const base = EVENT_INFO[event.kind]?.label ?? event.kind;
  const item = ITEM_NAMES[event.item_kind];
  const detail = event.kind === 'BOO_STATE' ? `${booStateInfo(event.from).label} → ${booStateInfo(event.to).label}`
    : event.kind === 'HIT' ? `하트 ${event.hp}` : item ? item : '';
  return `${formatTime(event.t)} ${base}${detail ? ` (${detail})` : ''}`;
}

/** 사건이 낼 기존 효과음 이름 (sounds/sfx/<이름>.mp3). 소리가 없는 사건은 null */
export function eventSound(event) {
  switch (event.kind) {
    case 'CANDY': return 'candy_get';
    case 'HIT': return 'hit_boing';
    case 'TREAT': return 'treat_done';
    case 'ITEM_PICKUP': return 'item_get';
    case 'ITEM_USE': return event.item_kind === 'cloak' ? 'invisible_on' : 'hourglass_start';
    case 'BOO_STATE': return event.to === 'chase' ? 'chase_alert' : null;
    default: return null;
  }
}

/** 0:07.3 모양 (분:초.소수 한 자리) */
export function formatTime(ms) {
  const safe = Number.isFinite(ms) ? Math.max(0, ms) : 0;
  const tenths = Math.floor(safe / 100);
  const minutes = Math.floor(tenths / 600);
  const seconds = Math.floor((tenths % 600) / 10);
  return `${minutes}:${String(seconds).padStart(2, '0')}.${tenths % 10}`;
}

/** map 좌표(m) → 캔버스 픽셀. 격자 0행은 지도 위쪽이다 (geometry.js의 셀 계산과 같은 방향) */
export function worldToCanvas(map, x, y, scale) {
  return [(x - map.ox) / map.res * scale, (map.h - (y - map.oy) / map.res) * scale];
}

/** 게이지 샘플 [[t, 값 0~1]]을 SVG 꺾은선 점 목록("x,y x,y ...")으로. 처음 값은 0 시각까지, 마지막 값은 끝까지 이어 그린다 */
export function gaugePoints(gauge, duration, width, height) {
  if (!gauge.length || !(duration > 0)) return `0,${height} ${width},${height}`;
  const x = t => Math.min(width, Math.max(0, t / duration * width));
  const y = v => height - Math.min(1, Math.max(0, v)) * height;
  const points = [[0, gauge[0][1]], ...gauge, [duration, gauge.at(-1)[1]]];
  return points.map(([t, v]) => `${x(t).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
}

/** 타임라인 위의 클릭 위치(0~1)를 재생 시각으로 */
export function ratioToTime(ratio, duration) {
  return Math.min(duration, Math.max(0, (Number.isFinite(ratio) ? ratio : 0) * duration));
}

/** 서버 오류 코드 → 사용자 문구 (GET /api/replays/{id}) */
export function replayErrorMessage(status) {
  return ({ 404: '이 기록에는 리플레이가 없습니다.', 409: '옛 버전의 리플레이라 열 수 없습니다.',
    410: '리플레이 파일을 찾을 수 없습니다.' })[status] ?? `리플레이를 불러오지 못했습니다 (${status})`;
}

/** 두 판(문서)의 사건을 항목별로 맞춘 비교표 행. time 행은 판마다 처음 일어난 시각 [ms](못 한 판은 null), count 행은 개수 */
export function compareRows(a, b) {
  const first = (doc, kind, keyOf) => {
    const out = new Map();
    for (const event of doc.events) if (event.kind === kind && !out.has(keyOf(event))) out.set(keyOf(event), event.t);
    return out;
  };
  const times = [];
  const add = (kind, keyOf, labelOf) => {
    const ma = first(a, kind, keyOf);
    const mb = first(b, kind, keyOf);
    for (const key of new Set([...ma.keys(), ...mb.keys()])) times.push({ label: labelOf(key), kind: 'time', a: ma.get(key) ?? null, b: mb.get(key) ?? null });
  };
  add('CANDY', event => event.candy_id, id => `사탕 ${id}`);
  add('TREAT', event => event.id, id => `트릿존 ${id} 완료`);
  add('ITEM_PICKUP', event => event.item_id, id => `아이템 획득 ${id}`);
  add('ITEM_USE', event => event.item_kind, kind => `${ITEM_NAMES[kind] ?? kind} 사용`);
  const earliest = row => Math.min(row.a ?? Infinity, row.b ?? Infinity);
  times.sort((x, y) => earliest(x) - earliest(y));                       // 먼저 일어난 항목이 위
  const count = (doc, test) => doc.events.filter(test).length;
  return [...times,
    { label: '피격 횟수', kind: 'count', a: count(a, e => e.kind === 'HIT'), b: count(b, e => e.kind === 'HIT') },
    { label: '부우에게 쫓긴 횟수', kind: 'count',
      a: count(a, e => e.kind === 'BOO_STATE' && e.to === 'chase'), b: count(b, e => e.kind === 'BOO_STATE' && e.to === 'chase') }];
}

/** 비교표 한 칸: 시각은 0:07.3, 개수는 숫자, 못 한 항목은 "-" */
export function cellText(row, value) {
  if (value == null) return '-';
  return row.kind === 'time' ? formatTime(value) : String(value);
}

/** 두 번째 판 − 첫 번째 판. 시각은 +1.2초(둘째가 늦음), 개수는 +1. 어느 쪽이든 못 한 항목은 "-" */
export function diffText(row) {
  if (row.a == null || row.b == null) return '-';
  const d = row.b - row.a;
  const sign = d > 0 ? '+' : d < 0 ? '−' : '';
  return row.kind === 'time' ? `${sign}${(Math.abs(d) / 1000).toFixed(1)}초` : `${sign}${Math.abs(d)}`;
}
