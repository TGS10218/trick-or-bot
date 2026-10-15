// 리플레이 화면 도우미: 버튼 상태, 사건 라벨·효과음 매핑, 시간 표시, 좌표 변환, 게이지 그래프, 오류 문구.

import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import test from 'node:test';
import {
  BOO_ON_MAP, BOO_TRAIL_COLOR, booStateInfo, cellText, compareRows, diffText, EVENT_INFO, eventLabel, eventSound, formatTime, gaugePoints, ratioToTime,
  replayAction, replayErrorMessage, worldToCanvas,
} from '../src/game/replayView.js';

const close = (actual, expected, tolerance = 1e-9) =>
  assert.ok(Math.abs(actual - expected) < tolerance, `${actual} != ${expected}`);

test('every row has a view button; only ready records enable it, and the others say why', () => {
  const ready = replayAction({ replay: 'ready' });
  assert.equal(ready.enabled, true);
  assert.equal(ready.label, '▶ 보기');
  assert.equal(ready.note, '');
  const notes = new Set();
  for (const state of ['none', 'missing', 'legacy']) {
    const action = replayAction({ replay: state });
    assert.equal(action.enabled, false);
    assert.equal(action.label, '보기');                         // 비활성일 때도 같은 "보기" 버튼
    assert.ok(action.note && action.title);
    notes.add(action.note);
  }
  assert.equal(notes.size, 3);                                // 이유가 서로 다르다
  for (const row of [{}, { replay: 'weird' }, undefined, null]) {   // replay 필드가 없는 옛 서버 등
    const action = replayAction(row);
    assert.deepEqual([action.enabled, action.label, action.note], [false, '보기', '미지원']);
  }
  assert.match(BOO_TRAIL_COLOR, /^#[0-9a-f]{6}$/i);           // 부우 길은 상태와 무관한 단색
  assert.equal(BOO_ON_MAP, false);                            // 지도 정렬 확인 전에는 부우를 그리지 않는다
});

test('every event kind the server can record has a label and a color, and sounds map to existing sfx files', () => {
  for (const kind of ['CANDY', 'HIT', 'TREAT', 'BOO_STATE', 'ITEM_PICKUP', 'ITEM_USE', 'PAUSE', 'RESUME']) {
    assert.ok(EVENT_INFO[kind].label && /^#[0-9a-f]{6}$/i.test(EVENT_INFO[kind].color), kind);
  }
  const cases = [
    [{ kind: 'CANDY' }, 'candy_get'], [{ kind: 'HIT' }, 'hit_boing'], [{ kind: 'TREAT' }, 'treat_done'],
    [{ kind: 'ITEM_PICKUP' }, 'item_get'], [{ kind: 'ITEM_USE', item_kind: 'hourglass' }, 'hourglass_start'],
    [{ kind: 'ITEM_USE', item_kind: 'cloak' }, 'invisible_on'], [{ kind: 'BOO_STATE', to: 'chase' }, 'chase_alert'],
    [{ kind: 'BOO_STATE', to: 'suspect' }, null], [{ kind: 'PAUSE' }, null], [{ kind: 'RESUME' }, null], [{ kind: 'UNKNOWN' }, null],
  ];
  for (const [event, sound] of cases) {
    assert.equal(eventSound(event), sound, JSON.stringify(event));
    if (sound) assert.ok(existsSync(new URL(`../public/assets/sounds/sfx/${sound}.mp3`, import.meta.url)), `${sound}.mp3`);
  }
});

test('event labels carry the time and the useful detail', () => {
  assert.equal(eventLabel({ t: 7300, kind: 'CANDY', candy_id: 'c1' }), '0:07.3 사탕');
  assert.equal(eventLabel({ t: 61000, kind: 'HIT', hp: 2 }), '1:01.0 피격 (하트 2)');
  assert.equal(eventLabel({ t: 100, kind: 'BOO_STATE', from: 'patrol', to: 'chase' }), '0:00.1 부우 상태 (순찰 → 추적)');
  assert.equal(eventLabel({ t: 0, kind: 'ITEM_USE', item_kind: 'cloak' }), '0:00.0 아이템 사용 (투명망토)');
  assert.equal(eventLabel({ t: 5, kind: 'MYSTERY' }), '0:00.0 MYSTERY');
  assert.equal(booStateInfo('suspect').label, '의심');
  assert.equal(booStateInfo('???').label, '???');
});

test('time is shown as m:ss.t and never shows negative or non-finite values', () => {
  assert.equal(formatTime(0), '0:00.0');
  assert.equal(formatTime(7349), '0:07.3');
  assert.equal(formatTime(59999), '0:59.9');
  assert.equal(formatTime(60000), '1:00.0');
  assert.equal(formatTime(187340), '3:07.3');
  for (const bad of [-5, NaN, Infinity, undefined, null]) assert.equal(formatTime(bad), '0:00.0');
});

test('world coordinates map to canvas pixels with row 0 at the top of the map', () => {
  const map = { res: 0.05, w: 93, h: 121, ox: -5.015, oy: -2.364 };
  const [x0, y0] = worldToCanvas(map, map.ox, map.oy, 4);                       // 지도 왼쪽 아래 모서리
  close(x0, 0); close(y0, 121 * 4);
  const [x1, y1] = worldToCanvas(map, map.ox + 93 * 0.05, map.oy + 121 * 0.05, 4);  // 오른쪽 위 모서리
  close(x1, 93 * 4); close(y1, 0);
  const [cx, cy] = worldToCanvas(map, -0.7, 3.0, 5);
  close(cx, (-0.7 + 5.015) / 0.05 * 5); close(cy, (121 - (3.0 + 2.364) / 0.05) * 5);
  assert.ok(y0 > y1);                                                            // y가 클수록 위쪽
});

test('the gauge graph spans the whole width, clamps values and handles empty input', () => {
  const points = gaugePoints([[0, 0], [5000, 1]], 10000, 1000, 80).split(' ');
  assert.deepEqual(points, ['0.0,80.0', '0.0,80.0', '500.0,0.0', '1000.0,0.0']);   // 처음 값은 0 시각, 마지막 값은 끝까지 이어진다
  assert.equal(gaugePoints([[0, 2], [100, -1]], 1000, 100, 10).split(' ')[1], '0.0,0.0');   // 범위 밖 값은 자른다
  assert.equal(gaugePoints([], 1000, 100, 10), '0,10 100,10');
  assert.equal(gaugePoints([[0, 1]], 0, 100, 10), '0,10 100,10');
});

test('timeline clicks convert to clamped times, and error codes have distinct messages', () => {
  assert.equal(ratioToTime(0.5, 10000), 5000);
  assert.equal(ratioToTime(-1, 10000), 0);
  assert.equal(ratioToTime(2, 10000), 10000);
  assert.equal(ratioToTime(NaN, 10000), 0);
  const messages = [404, 409, 410, 500].map(replayErrorMessage);
  assert.equal(new Set(messages).size, 4);
  assert.match(messages[3], /500/);
});

test('compareRows lines up the same items of two runs, orders them by time, and diffText says who was later', () => {
  const ev = (t, kind, extra = {}) => ({ t, kind, actor: 'pumpkin', x: null, y: null, ...extra });
  const mine = { events: [ev(5000, 'CANDY', { candy_id: 'c1' }), ev(9000, 'CANDY', { candy_id: 'c2' }), ev(7000, 'ITEM_USE', { item_kind: 'cloak', duration_s: 3 }),
    ev(8000, 'HIT', { actor: 'boo', hp: 2 }), ev(8500, 'BOO_STATE', { actor: 'boo', from: 'patrol', to: 'chase' })] };
  const other = { events: [ev(6200, 'CANDY', { candy_id: 'c1' }), ev(8000, 'TREAT', { id: 't1' }), ev(8100, 'HIT', { actor: 'boo', hp: 2 }), ev(8900, 'HIT', { actor: 'boo', hp: 1 })] };
  const rows = compareRows(mine, other);
  assert.deepEqual(rows.map(r => r.label), ['사탕 c1', '투명망토 사용', '트릿존 t1 완료', '사탕 c2', '피격 횟수', '부우에게 쫓긴 횟수']);   // 시각 순, 개수 행은 맨 아래
  assert.deepEqual(rows.map(r => [r.a, r.b]), [[5000, 6200], [7000, null], [null, 8000], [9000, null], [1, 2], [1, 0]]);
  assert.deepEqual(rows.map(diffText), ['+1.2초', '-', '-', '-', '+1', '−1']);
  assert.deepEqual([cellText(rows[0], 5000), cellText(rows[1], null), cellText(rows[4], 2)], ['0:05.0', '-', '2']);
  assert.equal(diffText({ kind: 'time', a: 7000, b: 4800 }), '−2.2초');
  assert.equal(diffText({ kind: 'time', a: 7000, b: 7000 }), '0.0초');
});
