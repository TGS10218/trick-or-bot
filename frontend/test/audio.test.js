// 음향 단위 시험 (TC-U-S6): 이벤트 후 1초 안에 재생, 음소거 시 무음
//
// 실행 (frontend 폴더에서):
//   node --test --test-reporter=spec test/audio.test.js   ← 이 시험만, 결과를 한 줄씩 보기 좋게
//   npm test                                              ← frontend 시험 전체
//
// 시험 항목 (src/game/audio.js):
//   1. 효과음   playSfx      사탕 획득 소리가 1초 안에 재생된다
//   2. 목소리   playVoice    부우 "뿌우?!"가 1초 안에 재생된다
//   3. 배경음   playBgm      1초 안에 반복 재생되고, 다른 곡을 틀면 앞 곡이 멈춘다 (한 번에 한 곡)
//   4. 음소거   setMuted     효과음·배경음·카운트다운 "띵"이 스피커까지 볼륨 0, 두근두근은 아예 재생하지 않는다
//   5. 음소거 해제           다시 들린다
//
// 방법: Node에는 브라우저 소리 기능(Web Audio)이 없어서, 실제 소리 대신
// "어떤 소리를 언제 틀었고, 스피커까지 가는 길의 볼륨이 얼마인지"를 기록하는 가짜 AudioContext를 쓴다.
// 음원 파일은 frontend/public/assets/sounds/ 의 실제 파일을 읽는다 (코드의 파일 이름이 틀리면 시험이 실패한다).
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const SOUNDS = new URL('../public/assets/sounds/', import.meta.url);

// ---- 가짜 Web Audio ----
function fakeParam(value) {
  return {
    value,
    setValueAtTime(v) { this.value = v; },
    linearRampToValueAtTime(v) { this.value = v; },
    exponentialRampToValueAtTime(v) { this.value = v; },
    cancelScheduledValues() {},
  };
}

// 노드가 어디로 연결됐는지 기록한다 (out)
function fakeNode(extra) {
  return { out: null, connect(next) { this.out = next; return next; }, ...extra };
}

const played = [];  // 재생을 시작한 소리 { name, at(ms) }

class FakeAudioContext {
  constructor() {
    this.currentTime = 0;
    this.state = 'running';
    this.destination = { name: 'destination' };
  }
  resume() { this.state = 'running'; }
  async decodeAudioData(data) { return { duration: 1, name: data.name }; }
  createGain() { return fakeNode({ gain: fakeParam(1) }); }
  createBufferSource() {
    return fakeNode({
      buffer: null, loop: false, loopStart: 0, loopEnd: 0, playbackRate: fakeParam(1), onended: null,
      start() { played.push({ node: this, name: this.buffer.name, at: Date.now() }); },
      stop() { this.stopped = true; },
      addEventListener() {},
    });
  }
  createOscillator() {
    return fakeNode({
      type: 'sine', frequency: fakeParam(440),
      start() { played.push({ node: this, name: 'oscillator', at: Date.now() }); },
      stop() {},
    });
  }
}
globalThis.window = { AudioContext: FakeAudioContext };

// fetch('/assets/sounds/...') 대신 실제 파일을 읽는다
globalThis.fetch = async (url) => {
  const path = new URL(url.replace('/assets/sounds/', ''), SOUNDS);
  const data = await readFile(path);
  return {
    async arrayBuffer() { return { name: url.replace('/assets/sounds/', '') }; },
    async json() { return JSON.parse(data); },
  };
};

const audio = await import('../src/game/audio.js');

// 소리가 스피커(destination)까지 가는 길의 볼륨을 모두 곱한다. 0이면 들리지 않는다
function loudness(node) {
  let volume = 1;
  let n = node.out;
  while (n && n.name !== 'destination') {
    volume *= n.gain.value;
    n = n.out;
  }
  assert.ok(n, '소리가 스피커까지 연결되지 않았다');
  return volume;
}

// 이름으로 마지막에 재생된 소리를 찾는다
function lastPlayed(name) {
  return played.filter(p => p.name === name).at(-1);
}

// ---- 시험 ----
test('효과음: 이벤트 후 1초 안에 재생된다', async () => {
  const t0 = Date.now();
  await audio.playSfx('candy_get');
  const p = lastPlayed('sfx/candy_get.mp3');
  assert.ok(p, '사탕 획득 소리가 재생되지 않았다');
  assert.ok(p.at - t0 < 1000, `재생까지 ${p.at - t0} ms`);
  assert.ok(loudness(p.node) > 0, '음소거가 아닌데 소리가 0이다');
});

test('목소리: 이벤트 후 1초 안에 재생된다', async () => {
  const t0 = Date.now();
  await audio.playVoice('boo_huh');
  const p = played.filter(x => x.name.startsWith('voice/boo_huh_')).at(-1);
  assert.ok(p, '부우 목소리가 재생되지 않았다');
  assert.ok(p.at - t0 < 1000, `재생까지 ${p.at - t0} ms`);
});

test('배경음: 1초 안에 재생되고, 한 번에 한 곡만 나온다', async () => {
  const t0 = Date.now();
  await audio.playBgm('patrol_sneaky');
  const patrol = lastPlayed('bgm/patrol_sneaky.mp3');
  assert.ok(patrol, '순찰 곡이 재생되지 않았다');
  assert.ok(patrol.at - t0 < 1000, `재생까지 ${patrol.at - t0} ms`);
  assert.equal(patrol.node.loop, true, '배경음은 반복되어야 한다');

  await audio.playBgm('chase_lv1');
  assert.ok(lastPlayed('bgm/chase_lv1.mp3'), '추적 곡이 재생되지 않았다');
  assert.equal(patrol.node.stopped, true, '새 곡을 틀면 앞 곡은 멈춰야 한다');
  audio.stopBgm();
});

test('음소거: 음원 파일 소리와 카운트다운 "띵"이 들리지 않는다', async () => {
  audio.setMuted(true);
  try {
    await audio.playSfx('hit_boing');
    assert.equal(loudness(lastPlayed('sfx/hit_boing.mp3').node), 0, '음소거인데 효과음이 들린다');

    await audio.playBgm('lobby');
    assert.equal(loudness(lastPlayed('bgm/lobby.mp3').node), 0, '음소거인데 배경음이 들린다');

    audio.playDing(true);
    assert.equal(loudness(lastPlayed('oscillator').node), 0, '음소거인데 "띵"이 들린다');

    // 두근두근은 음소거면 아예 만들지 않는다
    const before = played.length;
    audio.playHeartbeat(1);
    assert.equal(played.length, before, '음소거인데 두근두근이 재생됐다');
  } finally {
    audio.setMuted(false);
    audio.stopBgm();
  }
});

test('음소거를 풀면 다시 들린다', async () => {
  audio.setMuted(false);
  await audio.playSfx('candy_get');
  assert.ok(loudness(lastPlayed('sfx/candy_get.mp3').node) > 0, '음소거를 풀었는데 소리가 0이다');
});
