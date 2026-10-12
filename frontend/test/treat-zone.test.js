import assert from 'node:assert/strict';
import test from 'node:test';

import { TREAT_STEPS, dueTreatStep, newTreatState, tickTreatZone } from '../src/game/treatZone.js';

// 소리를 내는 시각(TREAT_STEPS)은 설정값이라 테스트에 숫자를 박지 않고 읽어서 쓴다.
const FIRST = TREAT_STEPS[0].at;
const LAST = TREAT_STEPS[TREAT_STEPS.length - 1].at;

// 존 안에서 tickMs 간격으로 untilMs까지 머물며 난 소리를 [시각, 파일 번호]로 모은다.
function stayInside(st, untilMs, tickMs = 100, game = 'run') {
  const played = [];
  for (let t = tickMs; t <= untilMs; t += tickMs) {
    const step = tickTreatZone(st, tickMs, true, game);
    if (step) played.push([t, step.voice]);
  }
  return played;
}

test('머문 시간이 각 시각에 닿을 때마다 정해진 파일이 한 번씩 난다', () => {
  const played = stayInside(newTreatState(), LAST + 5000);
  assert.deepEqual(
    played.map(([, voice]) => voice),
    TREAT_STEPS.map((step) => step.voice));
  // 확인 간격(100ms) 때문에 정해진 시각 직후 첫 확인에서 난다.
  played.forEach(([t], i) => assert.ok(t >= TREAT_STEPS[i].at && t < TREAT_STEPS[i].at + 100));
});

test('첫 시각 전에는 소리가 나지 않는다', () => {
  const st = newTreatState();
  assert.equal(tickTreatZone(st, FIRST - 1, true, 'run'), null);
});

test('존을 나갔다 들어와도 머문 시간이 이어진다', () => {
  const st = newTreatState();
  assert.equal(tickTreatZone(st, FIRST - 1, true, 'run'), null);   // 첫 시각 직전까지 머묾
  assert.equal(tickTreatZone(st, 60000, false, 'run'), null);      // 오래 밖에 있어도 시간은 그대로
  assert.equal(st.acc, FIRST - 1);
  assert.deepEqual(tickTreatZone(st, 1, true, 'run'), TREAT_STEPS[0]);   // 1ms만 더 머물면 소리
});

test('나가기 전에 난 소리는 다시 들어와도 또 나지 않는다', () => {
  const st = newTreatState();
  assert.deepEqual(tickTreatZone(st, FIRST, true, 'run'), TREAT_STEPS[0]);
  assert.equal(tickTreatZone(st, 5000, false, 'run'), null);
  assert.equal(tickTreatZone(st, 1, true, 'run'), null);           // 첫 소리는 이미 냈고 둘째 시각은 아직
  assert.deepEqual(tickTreatZone(st, TREAT_STEPS[1].at - FIRST, true, 'run'), TREAT_STEPS[1]);
});

test('끝까지 채운 뒤에는 그 라운드에서 더 나지 않는다', () => {
  const st = newTreatState();
  stayInside(st, LAST + 1000);
  assert.equal(st.fired, TREAT_STEPS.length);
  assert.equal(tickTreatZone(st, 60000, true, 'run'), null);
});

test('일시정지 동안은 시간이 쌓이지 않는다', () => {
  const st = newTreatState();
  assert.equal(tickTreatZone(st, 5000, true, 'paused'), null);
  assert.equal(st.acc, 0);
  assert.equal(tickTreatZone(st, FIRST - 1, true, 'run'), null);
});

test('라운드가 끝나거나 새로 시작하면 처음부터 센다', () => {
  for (const game of ['ready', 'clear', 'over']) {
    const st = newTreatState();
    tickTreatZone(st, FIRST, true, 'run');
    assert.equal(st.fired, 1);
    assert.equal(tickTreatZone(st, 100, true, game), null);
    assert.deepEqual(st, { acc: 0, fired: 0 }, `${game}에서 초기화되지 않았다`);
    assert.deepEqual(tickTreatZone(st, FIRST, true, 'run'), TREAT_STEPS[0]);   // 다음 라운드에서 다시 난다
  }
});

test('탭이 느려져 시간이 크게 건너뛰어도 한 번에 소리 하나만 돌려준다', () => {
  TREAT_STEPS.forEach((step, fired) => assert.deepEqual(dueTreatStep(LAST + 1000, fired), step));
  assert.equal(dueTreatStep(LAST + 1000, TREAT_STEPS.length), null);
});
