// 트릿존 소리: 펌킨이 존 안에 머문 시간(밀리초)이 TREAT_STEPS의 시각에 닿을 때마다 소리가 한 번씩 난다.
//   at: 존 안에 머문 시간의 합계,  voice: voice/pumpkin_tot_<번호>.mp3
// 머문 시간은 한 라운드 동안 누적된다. 존을 나갔다 다시 들어와도 지금까지 머문 시간과 이미 낸 소리는 그대로이고,
// 라운드가 끝나거나 새로 시작하면(게임 상태가 run·paused가 아니면) 처음부터 센다.
export const TREAT_STEPS = [
  { at: 1333, voice: 1 },
  { at: 2666, voice: 1 },
  { at: 4000, voice: 2 },
];

// 존 안에 머문 시간(elapsedMs)과 이미 낸 소리 수(fired)를 받아, 이번에 낼 소리를 돌려준다. 없으면 null.
// 한 번 부를 때 소리 하나만 돌려준다: 탭이 느려져 한 번에 여러 단계를 건너뛰어도 소리가 한꺼번에 겹치지 않는다.
export function dueTreatStep(elapsedMs, fired) {
  const step = TREAT_STEPS[fired];
  return step && elapsedMs >= step.at ? step : null;
}

// 존 하나의 상태: acc = 지금까지 머문 시간(ms), fired = 이번 라운드에 낸 소리 수
export function newTreatState() {
  return { acc: 0, fired: 0 };
}

// 일정 간격으로 존마다 한 번씩 부른다.
//   st      newTreatState()가 만든 상태 (이 함수가 직접 고친다)
//   dtMs    지난 호출 이후 흐른 시간
//   inside  펌킨이 지금 존 안에 있는지
//   game    게임 상태 ('ready' | 'run' | 'paused' | 'clear' | 'over')
// 이번에 낼 소리({ at, voice })를 돌려준다. 없으면 null.
export function tickTreatZone(st, dtMs, inside, game) {
  if (game !== 'run' && game !== 'paused') {   // 라운드 밖: 새 라운드를 위해 처음부터
    st.acc = 0;
    st.fired = 0;
    return null;
  }
  if (game === 'paused' || !inside) return null;   // 멈춘 동안과 존 밖에서는 시간도 소리도 그대로 보관
  st.acc += dtMs;
  const step = dueTreatStep(st.acc, st.fired);
  if (step) st.fired += 1;
  return step;
}
