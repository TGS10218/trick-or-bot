// 게임 소리. 효과음·목소리·배경음(mp3, public/assets/sounds)과 합성음(심장박동·부우·땡)을 Web Audio 로 재생하고
// 음량·음소거를 관리한다.

// 브라우저 정책상 사용자 입력(클릭·키) 뒤에 unlockAudio()를 불러야 소리가 난다.
let ctx = null;
let muted = false;

export function unlockAudio() {
  if (!ctx) ctx = new (window.AudioContext || window.webkitAudioContext)();
  if (ctx.state === 'suspended') ctx.resume();
}
export function setMuted(v) {
  muted = v;
  if (master) master.gain.value = v ? 0 : 1;  // 음원 파일 소리도 같이 끄고 켠다
}
export function isMuted() { return muted; }

// ---------------------------------------------------------------------------
// 종류별 볼륨 (설정 → 사운드의 조절바). 0 = 안 들림, 1 = 원래 크기
//   bgm   배경음
//   voice 대사
//   sfx   효과음 (버튼 클릭음, 카운트다운 "띵", 두근두근 포함)
// 볼륨과 음소거는 저장하지 않는다. 페이지를 새로 열면 항상 원래 크기·음소거 꺼짐으로 시작한다
// (시연 PC에서 누가 줄여 둬도 다음 사람에게 이어지지 않게)
// ---------------------------------------------------------------------------
const volumes = { bgm: 1, voice: 1, sfx: 1 };
const volumeNodes = { bgm: null, voice: null, sfx: null };  // 종류별 볼륨 노드 (getCtx에서 만든다)

export function getVolume(kind) {
  return volumes[kind];
}

export function setVolume(kind, value) {
  volumes[kind] = value;
  if (volumeNodes[kind]) volumeNodes[kind].gain.value = value;
}

function thump(at, freq, gain) {
  const o = ctx.createOscillator(), g = ctx.createGain();
  o.type = 'sine';
  o.frequency.setValueAtTime(freq, at);
  o.frequency.exponentialRampToValueAtTime(freq * 0.55, at + 0.12);
  g.gain.setValueAtTime(0.0001, at);
  g.gain.exponentialRampToValueAtTime(gain, at + 0.012);
  g.gain.exponentialRampToValueAtTime(0.0001, at + 0.18);
  o.connect(g).connect(volumeNodes.sfx);
  o.start(at); o.stop(at + 0.2);
}

// 심장 박동 한 번 (쿵-쿵). strength 0~1
export function playHeartbeat(strength) {
  if (!ctx || muted || ctx.state !== 'running') return;
  getCtx();  // 효과음 볼륨 노드가 아직 없으면 만든다
  const t = ctx.currentTime, v = 0.15 + 0.45 * strength;
  thump(t, 70, v);
  thump(t + 0.16, 58, v * 0.7);
  // 노트북 스피커는 100 Hz 아래가 거의 안 나서, 같은 박자에 높은 "톡"을 겹친다
  thump(t, 200, v * 0.5);
  thump(t + 0.16, 170, v * 0.35);
}

// 피격 "부우~": 내려가는 톱니파 + 떨림
export function playBoo() {
  if (!ctx || muted || ctx.state !== 'running') return;
  getCtx();  // 효과음 볼륨 노드가 아직 없으면 만든다
  const t = ctx.currentTime;
  const o = ctx.createOscillator(), lfo = ctx.createOscillator(), lg = ctx.createGain(), g = ctx.createGain();
  const f = ctx.createBiquadFilter();
  o.type = 'sawtooth';
  o.frequency.setValueAtTime(320, t);
  o.frequency.exponentialRampToValueAtTime(90, t + 0.7);
  lfo.frequency.value = 9; lg.gain.value = 18;
  lfo.connect(lg).connect(o.frequency);
  f.type = 'lowpass'; f.frequency.value = 1200;
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(0.35, t + 0.03);
  g.gain.exponentialRampToValueAtTime(0.0001, t + 0.8);
  o.connect(f).connect(g).connect(volumeNodes.sfx);
  o.start(t); lfo.start(t); o.stop(t + 0.85); lfo.stop(t + 0.85);
}

// ---------------------------------------------------------------------------
// 음원 파일 재생 (frontend/public/assets/sounds/, 목록과 출처는 CREDITS.md)
//   playBgm(이름) / stopBgm()  배경음. 한 곡만 나오고 bgm/loops.json의 구간을 끊김 없이 반복
//   setBgmPaused(true/false)   일시정지 동안 배경음 소리만 줄였다가 되돌린다 (곡은 이어진다)
//   playSfx(이름[, 시작초])    효과음 (시작초를 주면 파일의 그 지점부터)
//   playVoice(묶음[, 최소간격초[, 번호]])  대사. 묶음 안에서 무작위로 하나(번호를 주면 그 파일), 한 번에 하나만, 나오는 동안 배경음을 줄인다
//   stopGameSounds()           게임 중 효과음·대사를 한 번에 끈다 (게임 끝, 화면 나감)
//   playClick()                버튼 클릭음 (화면이 바뀌어도 끊기지 않음)
//   playDing(isStart)          카운트다운 "띵" (파일 없이 합성)
//   setVolume(종류, 0~1) / getVolume(종류)  종류별 볼륨 ('bgm' 배경음, 'voice' 대사, 'sfx' 효과음)
//   setMuted(true/false) / isMuted()       전체 음소거 (게임 중 M 키와 설정 화면이 같은 값)
// ---------------------------------------------------------------------------
const SOUND_DIR = '/assets/sounds/';

// 목소리 묶음별 파일의 버전 (파일 이름: 묶음_번호.mp3, 배열 순서가 번호 1, 2, ...). 표는 CREDITS.md
//   같은 녹음을 피치(+3·+5·+7)나 유령 효과로 바꾼 버전이 있다. 연달아 같은 버전이 나오지 않게 고른다
const PITCH_GHOST = ['+3', '+5', '+7', 'ghost', '+3', '+5', '+7', 'ghost'];  // 녹음 (1) 4개 + 녹음 (2) 4개
const VOICE_VERSIONS = {
  boo_huh: PITCH_GHOST, boo_angry: PITCH_GHOST,
  boo_gotcha: ['부우우', '부!'],  // 둘 다 유령 효과, 녹음이 다르다
  boo_no_candy: ['+5'], boo_hmm: ['+5'], boo_gate: ['+5'], boo_ending: ['+3'],
  pumpkin_phew: ['+2', '+4'], pumpkin_tot: ['+2', '+4'],
  boo_chase: ['+5 메아리', '+5 메아리', '+5 메아리'],  // 추적 시작: 먹지말라고 · 돌진 녹음 2 · 돌진 녹음 4 (빠라바라바라밤 없이 대사만)
  boo_dash: ['유령', '유령', '유령'],  // 돌진: 빠라바라바라밤 + 대사 (님거기서셈 · 유령달려어 · 돌진 녹음 1)
};

const buffers = {};     // 파일 경로 → 디코딩한 소리 (한 번만 불러온다)
let loops = null;       // bgm/loops.json
let master = null;      // 모든 소리가 마지막에 지나가는 볼륨 (M 키 음소거)
let bgmVolume = null;   // 배경음을 대사가 나오는 동안 줄이는 볼륨 (설정의 배경음 볼륨과는 따로)
let bgm = null;         // 지금 나오는 배경음 { name, src, gain }
const lastVoice = {};   // 묶음별 마지막 번호 (1부터)
const voiceTime = {};   // 묶음별 마지막 재생 시각 (초)
let voiceSrc = null;    // 지금 나오는 목소리 (목소리는 한 번에 하나만)
const gameSounds = new Set();  // 지금 나오는 게임 중 효과음·목소리

// 사용자 입력 전에도 만들 수 있다 (소리는 unlockAudio() 뒤에 나기 시작)
function getCtx() {
  if (!ctx) ctx = new (window.AudioContext || window.webkitAudioContext)();
  if (!master) {
    master = ctx.createGain();
    master.gain.value = muted ? 0 : 1;
    master.connect(ctx.destination);
    // 소리가 가는 길: 종류별 볼륨 → master(음소거) → 스피커
    volumeNodes.bgm = ctx.createGain();
    volumeNodes.voice = ctx.createGain();
    volumeNodes.sfx = ctx.createGain();
    volumeNodes.bgm.gain.value = volumes.bgm;
    volumeNodes.voice.gain.value = volumes.voice;
    volumeNodes.sfx.gain.value = volumes.sfx;
    volumeNodes.bgm.connect(master);
    volumeNodes.voice.connect(master);
    volumeNodes.sfx.connect(master);
    // 배경음은 대사용 볼륨(bgmVolume)을 한 번 더 거친다
    bgmVolume = ctx.createGain();
    bgmVolume.connect(volumeNodes.bgm);
  }
  return ctx;
}

async function load(path) {
  if (!buffers[path]) {
    const res = await fetch(SOUND_DIR + path);
    buffers[path] = await getCtx().decodeAudioData(await res.arrayBuffer());
  }
  return buffers[path];
}

// kind: 'sfx'(효과음) 또는 'voice'(대사). 그 종류의 볼륨을 거쳐 나간다
// startAt: 파일의 몇 초 지점부터 틀지 (0 = 처음부터)
function playBuffer(buf, kind, startAt = 0) {
  const src = getCtx().createBufferSource();
  src.buffer = buf;
  src.connect(volumeNodes[kind]);
  src.start(0, startAt);
  return src;
}

// 게임 중에 나는 효과음·목소리는 gameSounds에 모아 두고, 끝나면 목록에서 뺀다
function playGameSound(buf, kind, startAt = 0) {
  const src = playBuffer(buf, kind, startAt);
  gameSounds.add(src);
  src.onended = () => gameSounds.delete(src);
  return src;
}
export function stopGameSounds() {
  for (const src of gameSounds) src.stop();
  gameSounds.clear();
}

// startAt: 파일의 몇 초 지점부터 틀지 (일시정지 뒤 째깍을 끊긴 자리부터 이어 틀 때)
export async function playSfx(name, startAt = 0) {
  playGameSound(await load(`sfx/${name}.mp3`), 'sfx', startAt);
}

// 남은 시간 째깍: 모래시계로 시간이 멈추면 이것만 끊고, 풀리면 남은 시간에 맞는 자리부터 다시 튼다
let tickSrc = null;
export async function playTick(startAt = 0) {
  stopTick();
  tickSrc = playGameSound(await load('sfx/clock_tick.mp3'), 'sfx', startAt);
}
export function stopTick() {
  if (tickSrc) tickSrc.stop();
  tickSrc = null;
}

// 버튼 클릭음: 화면이 바뀌어도 끊기지 않게 따로 낸다
export async function playClick() {
  playBuffer(await load('sfx/ui_click.mp3'), 'sfx');
}

// minGapSec: 같은 묶음이 이 시간 안에 다시 나오지 않게 한다 (예: 부우 인식이 깜빡여도 "뿌우?!"가 연달아 나오지 않게)
// version: 묶음 안에서 재생할 파일 번호(1부터). 없으면 무작위. 번호만 정하고 싶으면 minGapSec에 0을 넘긴다
export async function playVoice(group, minGapSec = 0, version) {
  const now = performance.now() / 1000;
  if (voiceTime[group] != null && now - voiceTime[group] < minGapSec) return;
  voiceTime[group] = now;

  const n = version ?? pickVoice(group);
  lastVoice[group] = n;
  const buf = await load(`voice/${group}_${n}.mp3`);
  if (voiceSrc) voiceSrc.stop();  // 앞 목소리가 아직 나오고 있으면 끊고 새 목소리만
  voiceSrc = playGameSound(buf, 'voice');
  quietBgmWhile(voiceSrc);
}

// 묶음 안에서 무작위로 고르되, 방금 나온 것과 버전(피치·효과)이 다른 파일 중에서 고른다.
// 그런 파일이 없으면(버전이 하나뿐) 방금 나온 파일만 뺀다. 파일이 하나면 그 파일
function pickVoice(group) {
  const versions = VOICE_VERSIONS[group];
  const last = lastVoice[group];
  const all = versions.map((_, i) => i + 1);
  let pool = last ? all.filter((n) => versions[n - 1] !== versions[last - 1]) : all;
  if (!pool.length) pool = all.filter((n) => n !== last);
  if (!pool.length) pool = all;
  return pool[Math.floor(Math.random() * pool.length)];
}

// 대사가 잘 들리게: 대사가 나오는 동안 배경음을 35%로 줄였다가, 끝나면 1초 동안 원래 크기로 되돌린다
function quietBgmWhile(voice) {
  const t = ctx.currentTime;
  bgmVolume.gain.cancelScheduledValues(t);
  bgmVolume.gain.setValueAtTime(bgmVolume.gain.value, t);
  bgmVolume.gain.linearRampToValueAtTime(0.35, t + 0.25);
  voice.addEventListener('ended', () => {  // onended는 playGameSound가 쓰고 있어서 addEventListener로 하나 더 단다
    if (voiceSrc !== voice) return;  // 다음 대사가 이어서 나오고 있으면 그 대사가 끝날 때 되돌린다
    const end = ctx.currentTime;
    bgmVolume.gain.cancelScheduledValues(end);
    bgmVolume.gain.setValueAtTime(bgmVolume.gain.value, end);
    bgmVolume.gain.linearRampToValueAtTime(1, end + 1);
  });
}

// 배경음 바꾸기: 지금 곡은 0.5초 동안 줄이고, 새 곡은 0.5초 동안 키운다
//   speed: 재생 빠르기 (1 = 원래 빠르기). 빨라지면 음 높이도 같이 조금 올라간다
export async function playBgm(name, speed = 1) {
  if (bgm && bgm.name === name) return;
  stopBgm();
  const request = { name };  // 이번에 틀려는 곡
  bgm = request;
  if (!loops) loops = await (await fetch(SOUND_DIR + 'bgm/loops.json')).json();
  const buf = await load(`bgm/${name}.mp3`);
  if (bgm !== request) return;  // 파일을 받는 사이에 다른 곡이 요청됐으면 이 곡은 틀지 않는다

  const c = getCtx();
  const lp = loops[name];
  const src = c.createBufferSource();
  const gain = c.createGain();
  src.buffer = buf;
  src.loop = true;
  src.loopStart = lp.loopStart;
  src.loopEnd = lp.loopEnd;
  src.playbackRate.value = speed;
  gain.gain.setValueAtTime(0, c.currentTime);
  gain.gain.linearRampToValueAtTime(1, c.currentTime + 0.5);
  src.connect(gain).connect(bgmVolume);
  src.start(0, lp.startAt ?? 0);
  request.src = src;
  request.gain = gain;
}

// 일시정지: 배경음을 끄지 않고 소리만 0으로 줄인다. 재개하면 다시 키운다
//   곡은 뒤에서 계속 흐르므로, 재개해도 곡이 처음부터 다시 나오지 않는다
export function setBgmPaused(paused) {
  if (!bgm || !bgm.gain) return;  // 배경음이 없거나 아직 불러오는 중
  const trackVolume = bgm.gain.gain;  // 지금 나오는 곡의 볼륨
  const target = paused ? 0 : 1;      // 일시정지면 0, 재개면 원래 크기
  const t = ctx.currentTime;
  trackVolume.cancelScheduledValues(t);
  trackVolume.setValueAtTime(trackVolume.value, t);
  trackVolume.linearRampToValueAtTime(target, t + 0.3);
}

export function stopBgm() {
  if (!bgm) return;
  const { src, gain } = bgm;
  bgm = null;
  if (!src) return;  // 아직 불러오는 중이던 곡
  const t = ctx.currentTime;
  gain.gain.setValueAtTime(gain.gain.value, t);
  gain.gain.linearRampToValueAtTime(0, t + 0.5);
  src.stop(t + 0.5);
}

// 카운트다운 "띵" (실로폰 느낌: 맑은 기본음 + 높은 배음이 빨리 사라진다)
//   isStart: false = 3·2·1 (짧게), true = START! (한 옥타브 높게, 길게)
export function playDing(isStart) {
  const c = getCtx();
  const t = c.currentTime;
  const freq = isStart ? 2093 : 1047;  // C7 / C6
  const length = isStart ? 1.2 : 0.5;
  ding(t, freq, length, 0.3);
  ding(t, freq * 4, length * 0.3, 0.06);
}

function ding(at, freq, length, gain) {
  const o = ctx.createOscillator();
  const g = ctx.createGain();
  o.type = 'sine';
  o.frequency.value = freq;
  g.gain.setValueAtTime(0.0001, at);
  g.gain.exponentialRampToValueAtTime(gain, at + 0.005);
  g.gain.exponentialRampToValueAtTime(0.0001, at + length);
  o.connect(g).connect(volumeNodes.sfx);
  o.start(at);
  o.stop(at + length);
}
