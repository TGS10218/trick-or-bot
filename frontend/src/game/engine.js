// GameEngine. /ws/game·/ws/video 연결, 서버 메시지(상태·HUD·상호작용·사탕) 정리, 키·게임패드 입력 전송
// (이동 WASD, 아이템 1 모래시계·2 망토), 1인칭 영상 위 AR 표시와 미니맵 그리기. 게임 판정은 서버가 한다.

// 도망자(펌킨) 플레이 화면의 실시간 부분. React는 HUD만 그리고, 영상·AR·미니맵 canvas와 통신은 여기서 처리한다.
//   /api/session  : 정적 데이터 (레벨·맵·카메라) — 시작할 때 한 번
//   /ws/game      : 조작 입력, 위치 5 Hz, 상태·사탕·탈출문 이벤트
//   /ws/video     : 44바이트 헤더 + JPEG
import { cameraToPixel, makeOccluded, mapToCamera, unpackOcc } from './geometry.js';
import { BODY, GH, GW, SPRITE, candySprite, gateOpenness, renderGate } from './sprites.js';
import { booStateFromHud } from './booAnimation.js';
import { createGameClearTracker } from './gameClear.js';

const KEY_BITS = { KeyW: 1, KeyA: 2, KeyS: 4, KeyD: 8 };  // e.code라 한글 입력 상태에서도 동작
// 먹어 둔 아이템 사용: 1 = 모래시계, 2 = 투명망토. e.code라 한글 입력 상태에서도 동작
const USE_ITEM_KEYS = new Map([['Digit1', 'hourglass'], ['Numpad1', 'hourglass'], ['Digit2', 'cloak'], ['Numpad2', 'cloak']]);
// 서버가 items[].kind를 주지만, 종류가 없던 예전 메시지의 보유 아이템은 모래시계다
const itemKind = (item) => item.kind ?? 'hourglass';
const HEARTBEAT_MS = 100;
const PUMPKIN_START_METERS = 0.015;  // 서버의 1cm 양자화 경계에서 오가는 값으로 걷기를 시작하지 않는다
const PUMPKIN_MOVE_METERS = 0.005;
const PUMPKIN_STOP_MIN_MS = 400;
const PUMPKIN_STOP_MAX_MS = 1200;   // 1cm/s 이동도 1cm 반올림 좌표는 약 1초마다 바뀐다
const PUMPKIN_POSE_PERIOD_MS = 200;
const PUMPKIN_POSE_FRESH_MS = 650;   // 200ms pose 약 3회 누락 시 표시만 IDLE; pose·로봇·게임 판정은 그대로
const PUMPKIN_EVENT_LIMIT = 32;
// 게임패드 (브라우저 Gamepad API, PS4 · Xbox 표준 배치): 왼쪽 스틱 또는 방향키 → W/A/S/D 비트
const PAD_POLL_MS = 50;                // 게임패드는 이벤트가 없어 직접 읽는다 (20 Hz)
const PAD_DEADZONE = 0.5;              // 스틱을 이만큼 이상 밀어야 누른 것으로 본다
const PAD_UP = 12, PAD_DOWN = 13, PAD_LEFT = 14, PAD_RIGHT = 15;  // 표준 배치의 방향키 버튼 번호
const HEADER = 44, FLAG_POSE = 1;
const CANDY_R = 0.08;                  // 사탕 크기 기준 반지름 (m)
const GATE_W = 0.5;                    // 탈출문 폭 (m)
const ICON_MIN = 6, ICON_MAX = 140;    // 사탕 아이콘 반지름 한계 (canvas px)
const MINI_W = 260;                    // 미니맵 CSS 폭 (px)
const MINI_R = 1.0;                    // 미니맵에 보이는 반경 (m). 호박을 중심으로 이만큼만 보인다
const MINI_DIM = 0.65;                 // 반경 밖을 덮는 어둠의 진하기 (0 = 안 어두움, 1 = 완전히 가림)
// 미니맵 그림: 사탕 · 집은 상단 HUD와 같은 그림 묶음에서 잘라 쓰고, 나는 HUD 초상과 같은 펌킨 얼굴
//   (브라우저가 아닌 시험 환경에는 Image가 없어서 처음 그릴 때 불러온다)
const MINI_ICONS = { candy: [40, 178, 560, 292], house: [667, 675, 570, 495], houseDone: [40, 675, 570, 495] };
let miniIcons = null, miniFace = null;
function loadMinimapImages() {
  if (miniIcons) return;
  miniIcons = new Image(); miniIcons.src = '/assets/ui/top-hud-icons-v1.png';
  miniFace = new Image(); miniFace.src = '/assets/ui/pumpkin_face_idle.webp';
}

const wsUrl = (path) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}`;

export class GameEngine {
  constructor({ lv, video, minimap, onChange }) {
    this.lv = lv;
    this.video = video;
    this.vctx = video.getContext('2d');
    this.minimap = minimap;
    this.onChange = onChange;

    this.session = null;
    this.occluded = () => false;
    this.pose = null;                  // 펌킨 [x, y, yaw], 5 Hz
    this.boo = null;                   // 부우 [x, y, yaw], 5 Hz
    // Animation input is unknown until an actual HUD packet arrives. Legacy
    // bs='patrol' merges ROS IDLE/PATROL and stale state; it cannot recover them.
    this.booState = null;
    this.pumpkinAnimation = { generation: 0, moving: false, movingUntil: null, events: [] };
    this.pumpkinEventId = 0;
    this.pumpkinMotionPose = null;
    this.pumpkinMotionAnchor = null;
    this.pumpkinMotionProgress = null;
    this.pumpkinMotionDirection = null;
    this.pumpkinMotionProgressAt = null;
    this.pumpkinStopMs = PUMPKIN_STOP_MIN_MS;
    this.pumpkinItems = new Set();
    this.pumpkinItemBaselinePending = true;
    this.pumpkinItemRound = undefined;
    this.game = { s: 'ready', t0: null, dur: 0, r: null, el: null };
    this.clearTracker = createGameClearTracker();
    this.clearSnapshotPending = true;
    this.exitClear = { round: undefined, cleared: false, startedAt: null };
    this.collected = new Set();
    this.treatDone = new Set();        // 서버가 완료를 알린 트릿존 (미니맵 표시용)
    this.treatEvents = new Set();    // completed event IDs, separate from display snapshots
    this.interactions = null;
    this.interactionSnapshotPending = true;
    this.gate = { op: null, dw: null, need: 0 };
    this.gateOpenAt = null;            // 문이 열리기 시작한 시각 (performance.now)
    this.pendingGone = new Map();      // id → {ts, rx} 획득 측정
    this.debug = true;
    this.busy = false;
    this.spectator = false;            // 관전 모드: 다른 화면이 플레이 중이라 보기만 한다. 한 번 켜지면 이 화면을 나갈 때까지 유지
    this.connected = false;
    this.error = null;
    this.levelConflict = false;
    this.toast = null;                 // {text, n}
    this.pick = null;                  // 마지막 획득 측정 결과
    this.hud = { hp: 3, max: 3, bs: 'patrol', sg: 0, cc: 0 };  // 하트·부우 상태·의심 게이지·CCTV 감지
    this.hit = null;                   // 마지막 피격 {n, hp} (BOO!! 연출용)
    this.treatHit = null;              // 마지막 트릿존 완료 {n, id} (완료 빵빠레용, 늦게 들어온 화면은 울리지 않는다)
    this.wall = false;                 // 벽이 가까워 전진이 막히는 중 (Collision Monitor)
    this.notReady = undefined;         // 시작 준비 안내: undefined = 아직 모름, null = 펌킨·부우 모두 start_ready, 문자열 = 시작할 수 없는 이유
    this.det = null;                   // 부우 카메라의 펌킨 감지 상자 [cx, cy, w, h] (0~1), 없으면 null

    this.ws = null; this.wsVideo = null;
    this.gameReconnect = null; this.videoReconnect = null;
    this.seq = 0; this.mask = 0; this.heartbeat = null;
    this.keyMask = 0;                  // 키보드로 누른 비트
    this.padMask = 0;                  // 게임패드로 누른 비트 (마지막으로 읽은 값)
    this.pad = null;                   // 연결된 게임패드 이름, 없으면 null
    this.rtt = null; this.clockOffset = null; this.offsetSamples = [];
    this.pending = null; this.decoding = false; this.lastFrame = null;
    this.videoOn = false;              // 카메라 보기일 때만 /ws/video를 연다 (setVideo)
    this.vs = { frames: 0, bytes: 0, dropped: 0, lat: [], noPose: 0 };
    this.gs = { bytes: 0, msgs: 0 };
    this.stats = '';
    this.timers = [];
    this.stopped = false;
  }

  // ---- 수명 ----
  async start() {
    try {
      const r = await fetch(`/api/session?lv=${this.lv}`);
      if (!r.ok) throw new Error(r.status === 404 ? `Level ${this.lv}은 아직 준비 중입니다` : `세션 로드 실패 (${r.status})`);
      this.session = await r.json();
    } catch (e) {
      this.error = e.message;
      this.emit();
      return;
    }
    if (this.stopped) return;
    const occ = unpackOcc(this.session.map);
    this.occ = occ;
    this.occluded = makeOccluded(this.session.map, occ);
    this.game.dur = this.session.time;
    this.buildMinimapBase();
    this.drawMinimap();

    this.onKeyDown = this.onKeyDown.bind(this);
    this.onKeyUp = this.onKeyUp.bind(this);
    this.onBlur = () => { this.keyMask = 0; this.setMask(this.padMask); };  // 창을 벗어나면 키보드 키는 뗀 것으로
    this.onVisibility = () => { if (document.hidden) this.setMask(0); };
    addEventListener('keydown', this.onKeyDown);
    addEventListener('keyup', this.onKeyUp);
    addEventListener('blur', this.onBlur);
    document.addEventListener('visibilitychange', this.onVisibility);

    this.connectGame();
    if (this.videoOn) this.connectVideo();
    this.timers.push(setInterval(() => this.send({ t: 'ping', s: ++this.seq, c: performance.now() }), 2000));
    this.timers.push(setInterval(() => this.updateStats(), 1000));
    if (navigator.getGamepads) this.timers.push(setInterval(() => this.pollPad(), PAD_POLL_MS));
    this.emit();
  }

  destroy() {
    this.stopped = true;
    this.setMask(0);
    removeEventListener('keydown', this.onKeyDown);
    removeEventListener('keyup', this.onKeyUp);
    removeEventListener('blur', this.onBlur);
    document.removeEventListener('visibilitychange', this.onVisibility);
    this.timers.forEach(clearInterval);
    clearTimeout(this.gameReconnect); clearTimeout(this.videoReconnect);
    this.gameReconnect = this.videoReconnect = null;
    this.pending = null;
    this.stopHeartbeat();
    this.ws?.close();       // 서버는 연결이 끊기면 로봇을 정지시킨다
    this.wsVideo?.close();
  }

  emit() {
    if (!this.stopped) this.onChange(this.snapshot());
  }

  snapshot() {
    return {
      error: this.error, session: this.session, game: { ...this.game }, gate: { ...this.gate },
      exitClear: this.exitClear,
      collected: [...this.collected], treats: [...this.treatDone], busy: this.busy, spectator: this.spectator, pad: this.pad, connected: this.connected, mask: this.mask,
      debug: this.debug, toast: this.toast, notReady: this.notReady, pick: this.pick, stats: this.stats, statsBad: !!this.statsBad,
      hasVideo: !!this.lastFrame, hud: { ...this.hud }, hit: this.hit, treatHit: this.treatHit,
      pose: this.pose, boo: this.boo, booState: this.connected ? this.booState : null,
      pumpkinAnimation: {
        ...this.pumpkinAnimation,
        moving: this.connected && !this.levelConflict && this.game.s === 'run'
          && this.pumpkinAnimation.moving && performance.now() <= this.pumpkinAnimation.movingUntil,
        events: [...this.pumpkinAnimation.events],
      },
      wall: this.wall, det: this.det, interactions: this.interactions,
    };
  }

  // ---- 시간 (서버 시작 시각 기준, 브라우저 카운트다운) ----
  serverNow() { return (Date.now() + (this.clockOffset ?? 0)) / 1000; }
  remainingSec() {
    const g = this.game;
    if (g.s === 'ready' || g.t0 == null) return g.dur;
    if (g.frozen || g.s === 'paused' || g.s === 'clear' || g.s === 'over') return g.el == null ? 0 : Math.max(0, g.dur - g.el);  // 서버가 보낸 경과시간에서 멈춤
    return Math.max(0, g.t0 + g.dur - this.serverNow());
  }
  gateProgress() {
    return this.gate.op == null ? 0 : 1;  // 서버가 알린 탈출 가능 상태만 표시한다
  }
  allCollected() { return !!this.session && this.collected.size === this.session.candies.length; }

  // Animation events retain their order across React's batched renders. A full
  // snapshot starts a new generation; its already-collected objects stay silent.
  resetPumpkinAnimation() {
    this.pumpkinAnimation = { generation: this.pumpkinAnimation.generation + 1, moving: false, movingUntil: null, events: [] };
    this.resetPumpkinMotion();
    this.pumpkinItems.clear();
    this.pumpkinItemBaselinePending = true;
    this.pumpkinItemRound = undefined;
  }

  resetPumpkinMotion() {
    this.pumpkinMotionPose = null;
    this.pumpkinMotionAnchor = null;
    this.pumpkinMotionProgress = null;
    this.pumpkinMotionDirection = null;
    this.pumpkinMotionProgressAt = null;
    this.pumpkinStopMs = PUMPKIN_STOP_MIN_MS;
    this.pumpkinAnimation.moving = false;
    this.pumpkinAnimation.movingUntil = null;
  }

  updatePumpkinMotion(pose) {
    const now = performance.now();
    if (!this.connected || this.game.s !== 'run' || !Array.isArray(pose)
      || !Number.isFinite(pose[0]) || !Number.isFinite(pose[1])) {
      this.resetPumpkinMotion();
      return;
    }
    // A returning pose is a fresh baseline, not movement from the stale pose.
    const previous = now <= this.pumpkinAnimation.movingUntil ? this.pumpkinMotionPose : null;
    this.pumpkinMotionPose = pose;
    this.pumpkinAnimation.movingUntil = now + PUMPKIN_POSE_FRESH_MS;
    if (!previous) {
      this.pumpkinAnimation.moving = false;
      this.pumpkinMotionAnchor = pose;
      this.pumpkinMotionProgress = pose;
      this.pumpkinMotionDirection = null;
      this.pumpkinMotionProgressAt = null;
      this.pumpkinStopMs = PUMPKIN_STOP_MIN_MS;
      return;
    }

    const progress = this.pumpkinMotionProgress;
    const dx = pose[0] - progress[0], dy = pose[1] - progress[1];
    const distance = Math.hypot(dx, dy);
    const direction = this.pumpkinMotionDirection;
    // Do not keep WALK alive by adding distance from adjacent rounded positions
    // oscillating back and forth. A reversal needs the same net evidence as start.
    const advances = distance >= PUMPKIN_MOVE_METERS && (!direction
      || dx * direction[0] + dy * direction[1] >= 0 || distance >= PUMPKIN_START_METERS);
    if (advances) {
      const interval = this.pumpkinMotionProgressAt == null ? 0 : now - this.pumpkinMotionProgressAt;
      this.pumpkinStopMs = interval <= PUMPKIN_STOP_MAX_MS
        ? Math.min(PUMPKIN_STOP_MAX_MS, Math.max(PUMPKIN_STOP_MIN_MS, interval + PUMPKIN_POSE_PERIOD_MS))
        : PUMPKIN_STOP_MIN_MS;
      this.pumpkinMotionProgress = pose;
      this.pumpkinMotionDirection = [dx, dy];
      this.pumpkinMotionProgressAt = now;
    } else if (!this.pumpkinAnimation.moving && distance >= PUMPKIN_MOVE_METERS) {
      // Idle boundary noise is not a measured slow walking interval.
      this.pumpkinMotionProgressAt = null;
    }
    if (!this.pumpkinAnimation.moving) {
      const anchor = this.pumpkinMotionAnchor;
      this.pumpkinAnimation.moving = Math.hypot(pose[0] - anchor[0], pose[1] - anchor[1]) >= PUMPKIN_START_METERS;
    } else if (now - this.pumpkinMotionProgressAt >= this.pumpkinStopMs) {
      this.pumpkinAnimation.moving = false;
      this.pumpkinMotionAnchor = pose;
      this.pumpkinMotionProgress = pose;
      this.pumpkinMotionDirection = null;
      this.pumpkinMotionProgressAt = null;
      this.pumpkinStopMs = PUMPKIN_STOP_MIN_MS;
    }
  }

  addPumpkinEvent(type) {
    this.pumpkinAnimation.events = [...this.pumpkinAnimation.events,
      { id: ++this.pumpkinEventId, type }].slice(-PUMPKIN_EVENT_LIMIT);
  }

  updatePumpkinItems(message) {
    const collected = new Set((message.items ?? []).filter(item => item.collected).map(item => item.id));
    const sameRound = message.round === this.pumpkinItemRound;
    if (!this.pumpkinItemBaselinePending && sameRound && message.status === 'authoritative') {
      for (const id of collected) if (!this.pumpkinItems.has(id)) this.addPumpkinEvent('ITEM_COLLECTED');
      // A consumed held item whose effect is now active confirms its use (freeze for an
      // hourglass, cloak for a cloak). Key presses can be rejected; repeated effect
      // snapshots are not new uses.
      const heldBefore = new Set((this.interactions?.items ?? []).filter(item => item.held).map(item => item.id));
      for (const item of message.items ?? []) {
        const effectOn = itemKind(item) === 'cloak' ? message.effects?.pumpkin_cloaked : message.effects?.boo_frozen;
        if (effectOn === true && item.collected && !item.held && heldBefore.has(item.id)) this.addPumpkinEvent('ITEM_COLLECTED');
      }
    }
    this.pumpkinItems = collected;
    this.pumpkinItemRound = message.round;
    this.pumpkinItemBaselinePending = message.status !== 'authoritative';
  }

  // ---- /ws/game ----
  clearWebcamWarnings() {
    // A disconnected game socket cannot keep an old real-camera warning alive.
    // Preserve treatment progress, inventory and effects until their next snapshot.
    if (this.interactions) {
      const cleared = { ...this.interactions };
      for (const key of ['webcams', 'webcam']) {
        if (Array.isArray(cleared[key])) {
          cleared[key] = cleared[key].map(webcam => ({ ...webcam, detected: false, target: null }));
        }
      }
      this.interactions = cleared;
    }
    this.hud = { ...this.hud, cc: 0 };
  }

  connectGame() {
    if (this.stopped || (this.ws && this.ws.readyState <= WebSocket.OPEN)) return;
    clearTimeout(this.gameReconnect); this.gameReconnect = null;
    const ws = new WebSocket(wsUrl('/ws/game'));
    this.ws = ws;
    this.clearSnapshotPending = true;
    ws.onopen = () => {
      if (this.stopped || this.ws !== ws) { ws.close(); return; }
      this.busy = false; this.connected = true; this.booState = null;
      this.send({ t: 'ping', s: ++this.seq, c: performance.now() });
      this.emit();
    };
    const disconnect = () => {
      if (this.ws !== ws) return;
      this.ws = null;
      this.clearSnapshotPending = true;
      this.interactionSnapshotPending = true;
      this.clearWebcamWarnings();
      this.resetPumpkinAnimation();
      this.stopHeartbeat(); this.mask = 0; this.connected = false; this.wall = false; this.booState = null; this.notReady = undefined;
      this.emit();
      if (!this.stopped) this.gameReconnect = setTimeout(() => {
        this.gameReconnect = null; this.connectGame();
      }, 1000);
    };
    ws.onclose = disconnect;
    ws.onerror = () => {
      // Clear immediately, even if the browser delays its subsequent close event.
      // Detaching first also prevents queued messages from this socket relighting a fan.
      disconnect();
      ws.close();
    };
    ws.onmessage = (e) => { if (!this.stopped && this.ws === ws) this.onGameMessage(e.data); };
  }

  send(obj) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(obj));
  }

  sendStart() { this.send({ t: 'start', lv: this.lv }); }
  sendPause() { this.setMask(0); this.send({ t: 'pause' }); }
  sendResume() { this.send({ t: 'resume' }); }

  onGameMessage(raw) {
    if (this.stopped) return;
    this.gs.bytes += raw.length; this.gs.msgs++;
    const m = JSON.parse(raw);
    if (m.lv != null && m.lv !== this.lv) {
      if (m.t === 'st') {
        this.setMask(0);
        if (m.s === 'run' || m.s === 'paused') {
          this.levelConflict = true;
          this.error = `레벨 ${m.lv} 회차가 진행 중입니다. 종료 후 레벨 ${this.lv}을 시작해 주세요`;
        } else {
          this.game = { s: 'ready', t0: null, dur: this.session?.time ?? this.game.dur, r: null, el: null };
        }
        this.emit();
      }
      return; // 다른 회차의 수집·문·결과를 표시하거나 reset하지 않는다.
    }
    switch (m.t) {
      case 'a': {
        const d = performance.now() - m.c;
        this.rtt = this.rtt == null ? d : this.rtt * 0.8 + d * 0.2;
        // 왕복이 가장 짧았던 최근 표본으로 시계 차이를 추정 (서버 시각은 왕복의 중간이라고 가정)
        this.offsetSamples.push({ d, off: m.st * 1000 + d / 2 - Date.now() });
        if (this.offsetSamples.length > 20) this.offsetSamples.shift();
        this.clockOffset = this.offsetSamples.reduce((a, b) => (b.d < a.d ? b : a)).off;
        return;
      }
      case 'p':
        this.updatePumpkinMotion(m.a); // Missing/stale pose only idles the animation; keep the existing map pose policy.
        if (m.a) this.pose = m.a;
        if (m.b) this.boo = m.b;
        this.drawMinimap();
        this.emit();  // 두근두근(부우와의 거리)에 쓰므로 항상 갱신
        return;
      case 'st':
        if (this.levelConflict) { this.levelConflict = false; this.error = null; }
        // 레벨 선택에서 새로 들어왔는데 지난 회차가 끝난 상태로 남아 있으면 시작 전 상태로 되돌린다
        if (!this.sawState && (m.s === 'clear' || m.s === 'over')) fetch('/api/game/reset', { method: 'POST' }).catch(() => {});
        this.sawState = true;
        if (m.s !== this.game.s || m.round !== this.game.round) this.resetPumpkinMotion();
        this.game = { s: m.s, t0: m.t0 ?? null, dur: m.dur, r: m.r ?? null, el: m.el ?? null, round: m.round, frozen: m.frozen === true };
        this.exitClear = this.clearTracker.observe(this.game, { initial: this.clearSnapshotPending });
        this.clearSnapshotPending = false;
        if (m.s !== 'run') this.setMask(0);
        break;
      case 'gt': {
        const wasOpen = this.gate.op != null;
        this.gate = { op: m.op, dw: m.dw, need: m.need };
        // 열린 시각을 브라우저 시계로 옮겨 애니메이션 시작점으로 쓴다 (늦게 접속했으면 이미 다 열린 상태)
        this.gateOpenAt = m.op == null ? null : performance.now() - (this.serverNow() - m.op) * 1000;
        if (!wasOpen && m.op != null && this.serverNow() - m.op < 2) this.showToast('🚪 문이 열렸다! 안으로 들어가자');
        this.drawMinimap();
        break;
      }
      case 'interactions': {
        this.updatePumpkinItems(m);
        const heldBefore = new Set((this.interactions?.items ?? []).filter((item) => item.held).map((item) => item.id));
        this.interactions = { ...m, initial: this.interactionSnapshotPending };
        // 다시 접속해서 받은 첫 상태에서는 알리지 않는다. 먹은 순간만 안내한다
        const picked = (m.items ?? []).find((item) => item.held && !heldBefore.has(item.id));
        if (!this.interactionSnapshotPending && picked) {
          this.showToast(itemKind(picked) === 'cloak' ? '🧥 투명망토를 얻었다! 2번 키로 사용' : '⌛ 모래시계를 얻었다! 1번 키로 사용');
        }
        this.interactionSnapshotPending = false;
        if (m.status === 'authoritative') this.treatDone = new Set((m.treat ?? []).filter(item => item.completed).map(item => item.id));
        this.drawMinimap();
        break;
      }
      case 'hud':
        this.hud = { hp: m.hp, max: m.max, bs: m.bs, sg: m.sg, cc: m.cc };
        this.booState = booStateFromHud(m.bs);
        break;
      case 'hit':
        this.hit = { n: (this.hit?.n ?? 0) + 1, hp: m.hp };
        this.addPumpkinEvent('HIT');
        break;
      case 'wall': this.wall = !!m.on; break;
      case 'sr': this.notReady = m.m ?? null; break;
      case 'det': this.det = m.b; break;
      case 'err': this.showToast(m.m); break;
      case 'busy': this.busy = true; break;
      case 'own': this.busy = false; break;
      case 'role':
        if (m.r === 'watch' && !this.spectator) { this.setMask(0); this.spectator = true; }
        break;
      case 'cds':
        // Reset/reconnect snapshots send cds before the fresh HUD and then st.
        // Clear here, so a later round announcement cannot discard that HUD.
        this.booState = null;
        this.resetPumpkinAnimation();
        this.collected = new Set(m.ids);
        this.pendingGone.clear();
        this.drawMinimap();
        break;
      case 'tzs':
        this.treatDone = new Set(m.ids);
        this.treatEvents = new Set(m.ids);
        this.drawMinimap();
        break;
      case 'tz':
        // 서버 판정으로 트릿존 완료. 탈출 조건(사탕 + 트릿존)은 서버가 gt로 알린다
        if (this.treatEvents.has(m.id)) break;
        this.treatEvents.add(m.id);
        this.treatDone.add(m.id);
        this.treatHit = { n: (this.treatHit?.n ?? 0) + 1, id: m.id };
        this.drawMinimap();
        this.showToast(`🏠 트릿하우스 ${m.n}/${this.session?.treatZones?.length ?? m.n} 완료!`);
        break;
      case 'cd':
        // 서버 판정 결과만 따른다. 다음에 그리는 프레임부터 이 사탕을 빼고, 사라진 시각을 잰다
        if (!this.collected.has(m.id)) this.addPumpkinEvent('CANDY_COLLECTED');
        this.collected.add(m.id);
        this.pendingGone.set(m.id, { ts: m.ts * 1000, rx: Date.now() });
        this.drawMinimap();
        if (this.allCollected()) this.showToast(`🎃 달빛 사탕 ${m.n}개를 모두 모았다!`);
        break;
      default:
        return;
    }
    this.emit();
  }

  showToast(text) {
    this.toast = { text, n: (this.toast?.n ?? 0) + 1 };
  }

  // ---- 키 입력: 상태가 바뀔 때만 보내고, 누르는 동안 100 ms heartbeat ----
  setMask(next) {
    if (!next) this.keyMask = 0;       // 정지(창 숨김 · 일시정지 · 관전 등)되면 누르던 키도 뗀 것으로 본다
    if (next === this.mask) return;
    this.mask = next;
    this.send({ t: 'k', b: next, s: ++this.seq, c: performance.now() });
    if (next && !this.heartbeat) {
      this.heartbeat = setInterval(() => this.send({ t: 'h', s: ++this.seq, c: performance.now() }), HEARTBEAT_MS);
    }
    if (!next) this.stopHeartbeat();
    this.emit();
  }
  stopHeartbeat() { clearInterval(this.heartbeat); this.heartbeat = null; }

  onKeyDown(e) {
    if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;  // 닉네임 입력 중
    if (e.code === 'KeyG' && !e.repeat) { this.debug = !this.debug; this.emit(); return; }
    if (USE_ITEM_KEYS.has(e.code) && !e.ctrlKey && !e.metaKey && !e.altKey) {  // Ctrl+1 같은 브라우저 단축키는 건드리지 않는다
      if (!e.repeat) this.useItem(USE_ITEM_KEYS.get(e.code));
      return;
    }
    const bit = KEY_BITS[e.code];
    if (!bit || this.spectator) return;  // 관전 중에는 조작하지 않는다
    e.preventDefault();
    if (this.error || this.game.s !== 'run') return;  // 시작 카운트다운·일시정지·종료 때는 움직이지 않는다
    if (!e.repeat) { this.keyMask |= bit; this.setMask(this.keyMask | this.padMask); }
  }
  // 1번(모래시계)·2번(투명망토) 키: 먹어 둔 아이템 사용 요청. 그 종류를 가졌고 같은 효과가 도는 중이 아닐 때만 보내며,
  // 관전·일시정지·종료 후에는 보내지 않는다. 사용 여부는 서버가 판정하고 결과는 interactions로 돌아온다
  useItem(kind = 'hourglass') {
    if (this.spectator || this.error || this.game.s !== 'run') return false;
    if (!this.interactions?.items?.some((item) => item.held && itemKind(item) === kind)) return false;
    const effects = this.interactions.effects;
    if (kind === 'cloak' ? effects?.pumpkin_cloaked : effects?.boo_frozen) return false;
    this.send({ t: 'use', item: kind });
    return true;
  }

  onKeyUp(e) {
    const bit = KEY_BITS[e.code];
    if (bit) { this.keyMask &= ~bit; this.setMask(this.keyMask | this.padMask); }
  }

  // ---- 게임패드: 왼쪽 스틱 또는 방향키를 키보드와 같은 비트로 바꿔 합친다 ----
  // 브라우저는 페이지를 연 뒤 게임패드 버튼을 한 번 눌러야 게임패드를 알려 준다
  pollPad() {
    const pad = [...navigator.getGamepads()].find((p) => p && p.connected) ?? null;
    const name = pad ? pad.id.replace(/\s*\(.*$/, '') || '게임패드' : null;
    if (name !== this.pad) {
      this.pad = name;
      this.showToast(name ? `🎮 ${name} 연결됨` : '🎮 게임패드 연결 끊김');
      this.emit();
    }
    let bits = 0;
    if (pad && !this.spectator && !this.error && this.game.s === 'run' && !document.hidden) {
      const [x = 0, y = 0] = pad.axes;
      const on = (i) => !!pad.buttons[i]?.pressed;
      if (y < -PAD_DEADZONE || on(PAD_UP)) bits |= KEY_BITS.KeyW;
      if (y > PAD_DEADZONE || on(PAD_DOWN)) bits |= KEY_BITS.KeyS;
      if (x < -PAD_DEADZONE || on(PAD_LEFT)) bits |= KEY_BITS.KeyA;
      if (x > PAD_DEADZONE || on(PAD_RIGHT)) bits |= KEY_BITS.KeyD;
    }
    if (bits === this.padMask) return;
    this.padMask = bits;
    this.setMask(this.keyMask | bits);
  }

  // ---- /ws/video ----
  // 카메라 보기로 바꾸면 연결하고, 쿼터뷰로 돌아가면 끊는다 (쿼터뷰에서 영상 대역폭을 쓰지 않게)
  setVideo(on) {
    if (on === this.videoOn) return;
    this.videoOn = on;
    if (on) {
      if (this.session) this.connectVideo();  // 세션을 받기 전이면 start()가 연결한다
    } else {
      clearTimeout(this.videoReconnect); this.videoReconnect = null;
      const v = this.wsVideo;
      this.wsVideo = null; this.pending = null; this.lastFrame = null;
      v?.close();
    }
    this.emit();
  }

  connectVideo() {
    if (this.stopped || !this.videoOn || (this.wsVideo && this.wsVideo.readyState <= WebSocket.OPEN)) return;
    clearTimeout(this.videoReconnect); this.videoReconnect = null;
    const v = new WebSocket(wsUrl('/ws/video'));
    v.binaryType = 'arraybuffer';
    this.wsVideo = v;
    v.onmessage = (e) => {
      if (this.stopped || this.wsVideo !== v) return;
      this.vs.bytes += e.data.byteLength;
      if (this.pending) this.vs.dropped++;
      this.pending = e.data;  // 디코딩 중에 온 프레임은 최신 1장만 남긴다
      if (!this.decoding) this.decodeLatest();
    };
    v.onclose = () => {
      if (this.wsVideo !== v) return;
      this.wsVideo = null;
      if (!this.stopped && this.videoOn) this.videoReconnect = setTimeout(() => {
        this.videoReconnect = null; this.connectVideo();
      }, 1000);
    };
  }

  async decodeLatest() {
    this.decoding = true;
    while (this.pending && !this.stopped) {
      const buf = this.pending; this.pending = null;
      const dv = new DataView(buf);
      const meta = {
        seq: dv.getUint32(4, true),
        stamp: dv.getFloat64(8, true),
        pose: dv.getUint8(1) & FLAG_POSE ? Array.from({ length: 7 }, (_, i) => dv.getFloat32(16 + 4 * i, true)) : null,
      };
      try {
        const bmp = await createImageBitmap(new Blob([new Uint8Array(buf, HEADER)], { type: 'image/jpeg' }));
        if (this.stopped || !this.videoOn) { bmp.close(); break; }
        this.drawFrame(bmp, meta);
        bmp.close();
      } catch (err) { console.warn('JPEG 디코딩 실패', err); }
    }
    this.decoding = false;
  }

  drawFrame(bmp, meta) {
    const video = this.video, g = this.vctx, dpr = devicePixelRatio || 1;
    const W = Math.round(video.clientWidth * dpr), H = Math.round(video.clientHeight * dpr);
    if (video.width !== W || video.height !== H) { video.width = W; video.height = H; }
    // 비율 유지(contain): AR 좌표 변환에 같은 배율·오프셋을 쓴다
    const k = Math.min(W / bmp.width, H / bmp.height);
    const dw = bmp.width * k, dh = bmp.height * k, dx = (W - dw) / 2, dy = (H - dh) / 2;
    g.fillStyle = '#000'; g.fillRect(0, 0, W, H);
    g.drawImage(bmp, dx, dy, dw, dh);
    const firstFrame = !this.lastFrame;
    this.lastFrame = { ...meta, w: bmp.width, h: bmp.height, k, dx, dy };
    if (meta.pose && this.session) this.drawAR(this.lastFrame);
    if (this.pendingGone.size) this.reportGone();
    this.vs.frames++;
    if (!meta.pose) this.vs.noPose++;
    if (this.clockOffset != null) this.vs.lat.push(Date.now() + this.clockOffset - meta.stamp * 1000);
    if (firstFrame) this.emit();
  }

  // ---- AR ----
  // 바닥 점 하나를 화면에 놓을 수 있으면 {X, Y, pxPerM, dist} (canvas px), 벽 뒤·카메라 뒤·화면 밖이면 null
  placeOnFloor(f, x, y) {
    if (this.occluded(f.pose[0], f.pose[1], x, y)) return null;
    const pc = mapToCamera(f.pose, [x, y, 0]);
    if (pc[2] <= 0.05) return null;
    const cam = this.session.cam, [u, v] = cameraToPixel(cam, f, pc);
    if (u < 0 || u >= f.w || v < 0 || v >= f.h) return null;
    return { X: f.dx + u * f.k, Y: f.dy + v * f.k, pxPerM: cam.fx * (f.w / cam.w) / pc[2] * f.k, dist: Math.hypot(pc[0], pc[2]) };
  }

  drawAR(f) {
    const items = [];
    for (const cd of this.session.candies) {
      if (this.collected.has(cd.id)) continue;
      const p = this.placeOnFloor(f, cd.x, cd.y);
      if (p) items.push({ kind: 'candy', id: cd.id, ...p, r: Math.min(ICON_MAX, Math.max(ICON_MIN, p.pxPerM * CANDY_R)) });
    }
    this.drawGateZone(f);
    const gp = this.placeOnFloor(f, this.session.gate.x, this.session.gate.y);  // 탈출문은 항상 (잠김/열림)
    if (gp) items.push({ kind: 'gate', id: 'gate', ...gp });
    items.sort((a, b) => b.dist - a.dist);  // 먼 것부터 그려 가까운 것이 위에 오게
    const t = performance.now() / 1000;
    for (const it of items) it.kind === 'gate' ? this.drawGate(it, t) : this.drawCandy(it, t);
  }

  gateFront() {
    // gate.x/y는 공통 YAML의 실제 판정 중심이다. 그림 방향과 front로 밀지 않는다.
    const g = this.session.gate;
    return [g.x, g.y];
  }

  // 탈출존 표시: 서버가 알린 탈출 가능 상태를 그린다
  drawGateZone(f) {
    const [fx, fy] = this.gateFront(), R = this.session.gate.zoneR, N = 40, g = this.vctx;
    if (this.occluded(f.pose[0], f.pose[1], fx, fy)) return;
    const cam = this.session.cam;
    const pts = [];
    for (let i = 0; i <= N; i++) {
      const a = 2 * Math.PI * i / N;
      const pc = mapToCamera(f.pose, [fx + R * Math.cos(a), fy + R * Math.sin(a), 0]);
      if (pc[2] <= 0.05) { pts.push(null); continue; }
      const [u, v] = cameraToPixel(cam, f, pc);
      pts.push([f.dx + u * f.k, f.dy + v * f.k]);
    }
    const stroke = (to, style, width) => {
      g.strokeStyle = style; g.lineWidth = width; g.beginPath();
      let pen = false;
      for (let i = 0; i <= to; i++) {
        const p = pts[i];
        if (!p) { pen = false; continue; }
        if (pen) g.lineTo(p[0], p[1]); else g.moveTo(p[0], p[1]);
        pen = true;
      }
      g.stroke();
    };
    const dpr = devicePixelRatio || 1, pulse = 0.5 + 0.5 * Math.sin(performance.now() / 250);
    g.save();
    const rgb = this.gate.op != null ? '105,239,157' : '255,91,112';
    g.shadowColor = `rgba(${rgb},.9)`; g.shadowBlur = 14 * dpr;
    stroke(N, `rgba(${rgb},${0.55 + 0.25 * pulse})`, 3 * dpr);
    g.restore();
  }

  // 바닥 점(X, Y)에 그림자를 깔고, 그 위에 사탕을 띄운다
  drawCandy({ id, X, Y, r, dist }, t) {
    const g = this.vctx;
    const phase = id.charCodeAt(id.length - 1);         // 사탕마다 움직임이 어긋나게
    const bob = (Math.sin(t * 2.2 + phase) + 1) / 2;
    const bodyR = r * 0.7, cy = Y - r * (0.9 + 0.35 * bob);
    g.save();
    const sw = r * (1.15 - 0.25 * bob), sh = sw * 0.32;
    const sg = g.createRadialGradient(X, Y, 0, X, Y, sw);
    sg.addColorStop(0, `rgba(0,0,0,${0.55 - 0.2 * bob})`); sg.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = sg; g.beginPath(); g.ellipse(X, Y, sw, sh, 0, 0, 7); g.fill();
    const k = bodyR / BODY;
    g.translate(X, cy);
    g.rotate(Math.sin(t * 1.3 + phase) * 0.18);
    g.drawImage(candySprite, -SPRITE / 2 * k, -SPRITE / 2 * k, SPRITE * k, SPRITE * k);
    g.restore();
    this.arLabel(`${id} ${dist.toFixed(1)}m`, X, cy - bodyR * 1.9, r);
  }

  drawGate({ X, Y, pxPerM, dist }, t) {
    const g = this.vctx, open = gateOpenness(this.gateOpenAt);
    const w = Math.min(600, Math.max(18, pxPerM * GATE_W)), h = w * GH / GW;
    g.save();
    const sg = g.createRadialGradient(X, Y, 0, X, Y, w * 0.7);
    sg.addColorStop(0, open > 0 ? `rgba(255,160,40,${0.5 * open})` : 'rgba(0,0,0,.45)');
    sg.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = sg; g.beginPath(); g.ellipse(X, Y, w * 0.7, w * 0.2, 0, 0, 7); g.fill();
    g.translate(X - w / 2, Y - h); g.scale(w / GW, h / GH);
    renderGate(g, open, t, this.session.candies.map((c) => c.id), this.collected);
    g.restore();
    this.arLabel(`탈출문${this.gate.op == null ? '(잠김)' : ''} ${dist.toFixed(1)}m`, X, Y - h - 6, w / 3);
  }

  arLabel(text, X, Y, r) {
    if (!this.debug) return;
    const g = this.vctx;
    g.save();
    g.font = `${Math.max(11, Math.min(18, r * 0.45))}px monospace`;
    g.textAlign = 'center';
    g.fillStyle = 'rgba(0,0,0,.6)'; g.fillText(text, X + 1, Y + 1);
    g.fillStyle = '#fff'; g.fillText(text, X, Y);
    g.restore();
  }

  // ---- 획득 측정: 서버 판정 → 수신 → 화면에서 사라짐 ----
  reportGone() {
    const now = Date.now(), off = this.clockOffset ?? 0;
    for (const [id, e] of this.pendingGone) {
      const rx = e.rx + off - e.ts, gone = now + off - e.ts;
      console.log(`[획득] ${id} 판정→수신 ${rx.toFixed(0)} ms, 판정→화면에서 사라짐 ${gone.toFixed(0)} ms`);
      this.send({ t: 'cdlog', id, rx: Math.round(rx), gone: Math.round(gone) });
      this.pick = { id, rx: Math.round(rx), gone: Math.round(gone) };
    }
    this.pendingGone.clear();
    this.emit();
  }

  // ---- 미니맵: 지도 전체를 보여주되, 펌킨 주변(반경 MINI_R)만 밝고 나머지는 부드럽게 어둡게 덮는다 ----
  // 벽은 두껍고 매끈한 선으로, 사탕 · 집은 상단 HUD와 같은 그림, 탈출문은 잠김(자물쇠) / 열림(금빛), 나는 펌킨 얼굴 + 방향
  buildMinimapBase() {
    const m = this.session.map, dpr = devicePixelRatio || 1, c = this.minimap;
    c.style.height = `${Math.round(MINI_W * m.h / m.w)}px`;
    c.width = Math.round(MINI_W * dpr); c.height = Math.round(MINI_W * m.h / m.w * dpr);
    const base = document.createElement('canvas');
    base.width = c.width; base.height = c.height;
    const g = base.getContext('2d'), k = c.width / m.w;
    const floor = g.createLinearGradient(0, 0, 0, c.height);
    floor.addColorStop(0, '#2b1836'); floor.addColorStop(1, '#1d1026');
    g.fillStyle = floor; g.fillRect(0, 0, c.width, c.height);
    // 벽: 칸마다 둥근 점을 크게 찍어 이어지게 한다. 바깥 빛 → 몸통 → 밝은 윗면 순서로 세 번
    const wall = (radius, color, blur) => {
      g.fillStyle = color; g.shadowColor = color; g.shadowBlur = blur;
      g.beginPath();
      for (let r = 0; r < m.h; r++) {
        for (let col = 0; col < m.w; col++) {
          if (!this.occ[r * m.w + col]) continue;
          const u = (col + 0.5) * k, v = (r + 0.5) * k;
          g.moveTo(u + radius, v); g.arc(u, v, radius, 0, Math.PI * 2);
        }
      }
      g.fill();
      g.shadowBlur = 0;
    };
    wall(Math.max(k * 2.2, 4 * dpr), '#6c4d86', 10 * dpr);
    wall(Math.max(k * 1.5, 3 * dpr), '#a98bd0', 0);
    wall(Math.max(k * 0.7, 1.4 * dpr), '#e4d3fb', 0);
    this.miniBase = base;
  }

  drawMinimap() {
    if (!this.session || !this.miniBase) return;
    loadMinimapImages();
    const c = this.minimap, g = c.getContext('2d'), m = this.session.map, dpr = devicePixelRatio || 1;
    const k = c.width / m.w, ppm = k / m.res;           // 미니맵에서 1m = ppm px
    const toC = (x, y) => [(x - m.ox) / m.res * k, c.height - (y - m.oy) / m.res * k];
    const icon = (bounds, u, v, w) => {                 // 상단 HUD 그림 묶음(MINI_ICONS)에서 하나를 가운데 맞춰 그린다
      const h = w * bounds[3] / bounds[2];
      if (miniIcons.complete) g.drawImage(miniIcons, ...bounds, u - w / 2, v - h / 2, w, h);
    };

    // 1) 지도 전체와 모든 물체를 평소처럼 그린다
    g.drawImage(this.miniBase, 0, 0);
    for (const cd of this.session.candies) {           // 남은 사탕
      if (this.collected.has(cd.id)) continue;
      const [u, v] = toC(cd.x, cd.y);
      icon(MINI_ICONS.candy, u, v, 30 * dpr);
    }
    const collectedItems = new Set((this.interactions?.items ?? []).filter(item => item.collected).map(item => item.id));
    for (const item of this.session.items ?? []) {
      if (!item.enabled || collectedItems.has(item.id) || !['hourglass', 'cloak'].includes(item.kind)) continue;
      const [u, v] = toC(item.position.x, item.position.y);
      g.save(); g.translate(u, v); g.scale(1.3 * dpr, 1.3 * dpr);
      g.fillStyle = '#172035'; g.strokeStyle = item.kind === 'cloak' ? '#b8eaff' : '#ffdb85'; g.lineWidth = 1.8;
      g.beginPath(); g.arc(0, 0, 8, 0, Math.PI * 2); g.fill();
      g.beginPath();
      if (item.kind === 'hourglass') {
        g.moveTo(-4, -6); g.lineTo(4, -6); g.lineTo(-4, 6); g.lineTo(4, 6); g.lineTo(-4, -6);
      } else {
        g.moveTo(-6, 6); g.lineTo(-3, -4); g.quadraticCurveTo(0, -9, 3, -4);
        g.lineTo(6, 6); g.closePath();
        g.moveTo(-2, -2); g.quadraticCurveTo(0, -6, 2, -2);
      }
      g.stroke(); g.restore();
    }
    for (const z of this.session.treatZones ?? []) {   // 트릿존: 상단 HUD와 같은 집 그림. 다녀온 집은 불이 켜진 그림
      const [u, v] = toC(z.x, z.y);
      icon(this.treatDone.has(z.id) ? MINI_ICONS.houseDone : MINI_ICONS.house, u, v, 26 * dpr);
    }
    {                                                  // 탈출문: 잠김 = 회색 문 + 자물쇠, 열림 = 금빛 문 (서버의 gt.op)
      const [u, v] = toC(this.session.gate.x, this.session.gate.y), open = this.gate.op != null;
      g.save(); g.translate(u - 12 * dpr, v - 12 * dpr); g.scale(24 / 30 * dpr, 24 / 30 * dpr);
      if (open) { g.shadowColor = '#ffb02a'; g.shadowBlur = 10; }
      g.fillStyle = open ? '#ffd24a' : '#5c4f68'; g.strokeStyle = open ? '#fff3c4' : '#a796b4'; g.lineWidth = 2;
      g.beginPath(); g.moveTo(6, 28); g.lineTo(6, 9); g.arc(15, 9, 9, Math.PI, 0); g.lineTo(24, 28); g.closePath(); g.fill(); g.stroke();
      g.shadowBlur = 0;
      if (open) {
        g.fillStyle = '#fff6d8';
        g.beginPath(); g.moveTo(10, 28); g.lineTo(10, 11); g.arc(15, 11, 5, Math.PI, 0); g.lineTo(20, 28); g.closePath(); g.fill();
      } else {
        g.fillStyle = g.strokeStyle = '#d9cde3';
        g.fillRect(10, 15, 10, 8);
        g.beginPath(); g.arc(15, 14, 3, Math.PI, 0); g.stroke();
      }
      g.restore();
    }
    if (this.boo) {                                    // 부우: 하얀 유령 (항상 그림, 반경 밖이면 아래 어둠에 덮임)
      const [u, v] = toC(this.boo[0], this.boo[1]), r = 6 * dpr;
      g.fillStyle = '#f4f4ff';
      g.beginPath(); g.arc(u, v - r * 0.2, r, Math.PI, 0); g.lineTo(u + r, v + r * 0.9);
      for (let i = 0; i < 3; i++) g.lineTo(u + r - (i + 0.5) * (2 * r / 3), v + r * (i % 2 ? 0.9 : 0.5));
      g.lineTo(u - r, v + r * 0.9); g.closePath(); g.fill();
      g.fillStyle = '#222';
      g.beginPath(); g.arc(u - r * 0.35, v - r * 0.2, r * 0.18, 0, 7); g.arc(u + r * 0.35, v - r * 0.2, r * 0.18, 0, 7); g.fill();
    }

    // 2) 전체를 어둡게 덮되, 펌킨 주변은 손전등처럼 밝게 (가장자리는 부드럽게)
    if (this.pose) {
      const [u, v] = toC(this.pose[0], this.pose[1]), R = MINI_R * ppm;
      const fog = g.createRadialGradient(u, v, R * 0.75, u, v, R * 1.35);
      fog.addColorStop(0, 'rgba(8, 3, 14, 0)'); fog.addColorStop(1, `rgba(8, 3, 14, ${MINI_DIM})`);
      g.fillStyle = fog;
    } else {
      g.fillStyle = `rgba(8, 3, 14, ${MINI_DIM})`;
    }
    g.fillRect(0, 0, c.width, c.height);

    // 3) 나(펌킨): 어둠 위에 그려서 항상 밝게. 펌킨 얼굴 + 금빛 테두리 + 바라보는 방향 화살표
    if (this.pose) {
      const [u, v] = toC(this.pose[0], this.pose[1]), yaw = this.pose[2], r = 15 * dpr;
      g.save(); g.translate(u, v);
      g.rotate(-yaw);                                  // 지도 위쪽이 +y라 화면 각도는 -yaw
      g.fillStyle = '#ffe2a0';
      g.beginPath(); g.moveTo(r + 10 * dpr, 0); g.lineTo(r + 1 * dpr, -7 * dpr); g.lineTo(r + 1 * dpr, 7 * dpr); g.closePath(); g.fill();
      g.rotate(yaw);
      g.fillStyle = '#2a1836'; g.beginPath(); g.arc(0, 0, r, 0, Math.PI * 2); g.fill();
      if (miniFace.complete && miniFace.naturalWidth) {
        g.save(); g.beginPath(); g.arc(0, 0, r - 1.5 * dpr, 0, Math.PI * 2); g.clip();
        const w = 2 * r, h = w * miniFace.naturalHeight / miniFace.naturalWidth;
        g.drawImage(miniFace, -r, -r + 0.2 * r, w, h);
        g.restore();
      }
      g.strokeStyle = '#e6b04a'; g.lineWidth = 3 * dpr;
      g.beginPath(); g.arc(0, 0, r, 0, Math.PI * 2); g.stroke();
      g.restore();
    }
  }

  // ---- 개발용 수치 (G) ----
  updateStats() {
    const vs = this.vs, gs = this.gs;
    const lat = vs.lat.length ? vs.lat.reduce((a, b) => a + b) / vs.lat.length : null;
    const vk = vs.bytes * 8 / 1000, gk = gs.bytes * 8 / 1000;
    const lines = [
      this.spectator ? '관전 모드 — 조작할 수 없음'
        : this.busy ? '다른 탭이 조작 중 — 이 탭에서 키를 누르면 가져옴'
        : this.rtt == null ? '입력 RTT —' : `입력 RTT ${this.rtt.toFixed(0)} ms`,
      `영상 ${vs.frames} fps  ${vk.toFixed(0)} kbps  지연 ${lat == null ? '—' : `${lat.toFixed(0)} ms`}` +
        (vs.dropped ? `  건너뜀 ${vs.dropped}` : '') + (vs.noPose ? `  포즈 없음 ${vs.noPose}` : '') +
        (this.lastFrame ? `  ${this.lastFrame.w}×${this.lastFrame.h}` : ''),
      `게임 ${gs.msgs} msg/s  ${gk.toFixed(1)} kbps   합계 ${(vk + gk).toFixed(0)} kbps`,
    ];
    this.statsBad = (lat != null && lat > 500) || vk > 2000 || (this.rtt ?? 0) > 300 || this.busy;
    this.stats = lines.join('\n');
    Object.assign(vs, { frames: 0, bytes: 0, dropped: 0, lat: [], noPose: 0 });
    Object.assign(gs, { bytes: 0, msgs: 0 });
    if (this.debug) this.emit();
  }
}
