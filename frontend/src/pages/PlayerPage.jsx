// 플레이어 게임 화면. GameEngine 을 만들어 쿼터뷰·1인칭 영상·HUD·미니맵·소리·
// 일시정지/결과 오버레이를 한데 묶는다.

import React, { useEffect, useRef, useState } from 'react';
import { GameEngine } from '../game/engine.js';
import TopHud from '../game/TopHud.jsx';
import { CctvAlert, CctvEdge, HudDefs, ScreenEffects, StatusBar, SuspicionGauge } from '../game/Hud.jsx';
import {
  isMuted, playBgm, playDing, playHeartbeat, playSfx, playTick, playVoice, setBgmPaused, setMuted, stopBgm, stopGameSounds,
  stopTick, unlockAudio,
} from '../game/audio.js';
import { createTreatEventTracker } from '../game/treatZone.js';
import QuarterView from '../game/QuarterView.jsx';   // ★ 3D 쿼터뷰
import ClearOverlay from '../game/ClearOverlay.jsx';
import { ReadyOverlay, GameOverOverlay } from '../game/RoundOverlays.jsx';
import { useVideoFeed } from '../game/useVideoFeed.js';
import '../game/game.css';

// 도망자(펌킨) 플레이 화면: 3D 쿼터뷰 또는 펌킨 카메라(AMR) 영상 + HUD. 실시간 처리는 GameEngine, 여기서는 HUD와 화면 전환만 그린다.
//   V = 쿼터뷰 ↔ 카메라 전환 (화면마다 따로, 마지막 선택을 기억). 카메라 보기에서만 영상을 받고 쿼터뷰는 멈춘다
//   ready → (Enter/시작) → run → clear: 닉네임 입력 → 리더보드
//                              → over : 레벨 선택으로
//                   run ↔ (ESC) paused : 재개(3초 카운트다운) 또는 종료 → 레벨 선택
//   관전 모드(spectator): 다른 화면이 플레이 중인 판에 들어오면 서버가 watch로 알린다.
//   같은 쿼터뷰·HUD를 보여 주되 키 입력·시작·재시작·기록 저장은 하지 않는다.
export default function PlayerPage({ selectedLevel, onRestart, onLeaderboard }) {
  const videoRef = useRef(null);
  const miniRef = useRef(null);
  const engineRef = useRef(null);
  const [snap, setSnap] = useState(null);
  const [, setTick] = useState(0);  // 타이머·화면 갱신용
  const [muted, setMutedState] = useState(isMuted());
  const [view, setView] = useState(loadView);  // 'quarter' | 'camera'
  const [pumpkinClip, setPumpkinClip] = useState('IDLE');  // 3D 펌킨이 지금 하는 애니메이션 (초상 표정)
  const [completedClearRound, setCompletedClearRound] = useState(null);
  const showingResult = snap?.game?.s === 'clear' || snap?.game?.s === 'over';
  const displayedView = showingResult ? 'quarter' : view;
  const viewRef = useRef(displayedView);
  viewRef.current = displayedView;

  useEffect(() => {
    const engine = new GameEngine({ lv: selectedLevel, video: videoRef.current, minimap: miniRef.current, onChange: setSnap });
    engineRef.current = engine;
    engine.setVideo(viewRef.current === 'camera');
    engine.start();
    const timer = setInterval(() => setTick((n) => n + 1), 100);
    return () => { clearInterval(timer); engine.destroy(); };
  }, [selectedLevel]);

  useEffect(() => {
    engineRef.current?.setVideo(displayedView === 'camera');
  }, [displayedView]);
  useEffect(() => { saveView(view); }, [view]);

  // 소리는 사용자 입력 뒤에만 켤 수 있다. M = 소리 끄기/켜기, V = 쿼터뷰 ↔ 카메라
  useEffect(() => {
    const unlock = () => unlockAudio();
    const onKey = (e) => {
      unlock();
      if (e.repeat || e.target instanceof HTMLInputElement) return;  // 닉네임 입력 중
      if (e.code === 'KeyM') { setMuted(!isMuted()); setMutedState(isMuted()); }
      if (e.code === 'KeyV') setView((v) => (v === 'camera' ? 'quarter' : 'camera'));
    };
    addEventListener('pointerdown', unlock);
    addEventListener('keydown', onKey);
    return () => { removeEventListener('pointerdown', unlock); removeEventListener('keydown', onKey); };
  }, []);

  const engine = engineRef.current;
  const s = snap;
  const session = s?.session;
  const game = s?.game ?? { s: 'ready' };
  const collected = new Set(s?.collected ?? []);
  const total = session?.candies.length ?? 3;
  const watching = !!s?.spectator;
  const exitEnabled = s?.gate?.op != null;
  // 먹고 아직 안 쓴 아이템 개수 (서버 상태). 종류가 없던 예전 메시지의 아이템은 모래시계다
  const heldCount = (kind) => (s?.interactions?.items ?? []).filter((item) => item.held && (item.kind ?? 'hourglass') === kind).length;
  const effects = s?.interactions?.effects;

  // 두근두근: 부우와의 거리(5 Hz 위치)로 0~1. 반경 밖이면 0. 벽은 무시 (데바데 공포 반경처럼)
  const hud = s?.hud ?? { hp: 3, max: 3, bs: 'patrol', sg: 0, cc: 0 };
  const beatR = session?.hud?.heartbeatR ?? 2;
  const dist = s?.pose && s?.boo ? Math.hypot(s.pose[0] - s.boo[0], s.pose[1] - s.boo[1]) : Infinity;
  const heartbeat = game.s === 'run' && dist < beatR ? 1 - dist / beatR : 0;
  const chase = game.s === 'run' && hud.bs === 'chase';
  const beatEffect = chase ? 0 : heartbeat;  // 추적 중에는 추적 효과만 보이게 두근두근 화면 효과는 끈다
  useHeartbeatSound(heartbeat);
  const shake = useHitShake(s?.hit);

  const remaining = engine && session ? Math.ceil(engine.remainingSec()) : null;
  useGameSounds(s, remaining);
  useTreatZones(s);
  const treats = new Set(s?.treats ?? []);   // 이번 판에 완료한 트릿존 id (서버 판정)
  const timerText = remaining == null ? '--:--' : `${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, '0')}`;

  return (
    <div className={`pr-screen ${s?.debug ? '' : 'pr-nodebug'} ${shake ? 'pr-shake' : ''}`}>
      <HudDefs />
      {/* ★ 맨 아래 층: 3D 쿼터뷰. 지도·위치는 GameEngine이 받은 값을 그대로 넘긴다 */}
      {session && (
        <QuarterView
          session={session} pose={s?.pose} boo={s?.boo} booState={s?.booState} booRound={game.round}
          pumpkinAnimation={s?.pumpkinAnimation} pumpkinGame={game}
          exitClear={s?.exitClear}
          collected={s?.collected} gate={s?.gate} artZonePreview={s?.interactions} frozen={game.s === 'paused' || game.s === 'over' || displayedView === 'camera'}
          onPumpkinClip={setPumpkinClip}
          onExitClearComplete={setCompletedClearRound}
        />
      )}
      {/* 펌킨 카메라 영상 + 사탕 · 탈출문 AR (GameEngine이 그린다). 쿼터뷰일 때는 숨김 */}
      <canvas ref={videoRef} className="pr-video" style={{ display: displayedView === 'camera' ? 'block' : 'none' }} />
      {displayedView === 'camera' && !s?.hasVideo && <div className="pr-cam-wait">펌킨 카메라 연결 중…</div>}
      <ScreenEffects heartbeat={beatEffect} chase={chase} hit={s?.hit} />
      <CctvEdge on={game.s === 'run' && !!hud.cc} />

      {/* 상단 HUD: 기존 서버 상태를 그대로 표시한다. */}
      <TopHud
        timerText={timerText} warn={game.s === 'run' && remaining != null && remaining <= 30}
        candies={session?.candies ?? []} collected={collected}
        treatZones={session?.treatZones ?? []} treats={treats} view={displayedView}
        minimapHeight={session ? Math.round(260 * session.map.h / session.map.w) : 260}
        onViewChange={(e) => { e.currentTarget.blur(); setView((v) => (v === 'camera' ? 'quarter' : 'camera')); }}
      >
        <FadeOut show={s?.interactions?.effects?.boo_frozen === true}>
          <span className="pr-freeze">❄ 부우 · 타이머 정지 {Math.ceil(s?.interactions?.effects?.freeze_remaining_s ?? 0)}초</span>
        </FadeOut>
        <FadeOut show={s?.interactions?.effects?.pumpkin_cloaked === true}>
          <span className="pr-cloak" role="status">✧ 투명망토 {Math.ceil(s?.interactions?.effects?.cloak_remaining_s ?? 0)}초</span>
        </FadeOut>
        <FadeOut show={game.s === 'run' && exitEnabled} wide><GateHint /></FadeOut>
        <Toast toast={s?.toast} />
        <CctvAlert on={game.s === 'run' && !!hud.cc} />
      </TopHud>

      {/* 우측 상단: 미니맵 */}
      <canvas ref={miniRef} className="pr-minimap" />

      {/* 왼쪽 하단 상태 바, 중앙 하단 의심 게이지 */}
      {session && (
        <StatusBar
          hud={hud} heartbeat={beatEffect}
          // 카메라 보기에서는 3D 펌킨이 멈춰 표정이 안 바뀌므로 평소 얼굴을 보여 준다
          pumpkinClip={displayedView === 'camera' ? 'IDLE' : pumpkinClip}
          // 이 레벨에 놓인 아이템 종류만 칸을 보여 준다 (종류가 없던 예전 메시지의 아이템은 모래시계)
          itemKinds={(session.items ?? []).map((item) => item.kind ?? 'hourglass')}
          items={{
            // 관전 화면은 쓸 수 없으니 보유 표시를 하지 않는다
            hourglass: {
              held: !watching && game.s === 'run' ? heldCount('hourglass') : 0,
              active: effects?.boo_frozen === true,
              remaining: effects?.freeze_remaining_s ?? 0,
            },
            cloak: {
              held: !watching && game.s === 'run' ? heldCount('cloak') : 0,
              active: effects?.pumpkin_cloaked === true,
              remaining: effects?.cloak_remaining_s ?? 0,
            },
          }}
        />
      )}
      {game.s === 'run' && <SuspicionGauge sg={hud.sg} chase={chase} />}
      <BooCam running={game.s === 'run'} bs={hud.bs} det={s?.det} cloaked={s?.interactions?.effects?.pumpkin_cloaked === true} />

      {watching ? <div className="pr-watch">👀 관전 중 · 조작할 수 없어요</div> : (
        <>
          <WallHint on={!!s?.wall} />
          <Keys mask={s?.mask ?? 0} pad={s?.pad} />
        </>
      )}

      {session?.mock && s?.debug && game.s === 'run' && !watching && <HudPreview session={session} pose={s?.pose} interactions={s?.interactions} />}
      {muted && <div className="pr-muted">🔇 소리 꺼짐 (M)</div>}

      <div className="pr-debug">
        <div className={s?.statsBad ? 'bad' : ''}>{s?.connected ? s.stats : '서버 연결 중…'}</div>
        {s?.pick && <div className={s.pick.gone > 500 ? 'bad' : 'pick'}>획득 {s.pick.id}: 판정→사라짐 {s.pick.gone} ms (수신 {s.pick.rx} ms)</div>}
        {session && (
          <div>
            Lv.{session.lv} {session.name}{session.mock ? ' (MOCK)' : ''}  상태 {game.s}{'\n'}
            {s.pose ? `펌킨 ${s.pose[0].toFixed(2)}, ${s.pose[1].toFixed(2)}` : '펌킨 —'}   {s.boo ? `부우 ${s.boo[0].toFixed(2)}, ${s.boo[1].toFixed(2)}` : '부우 —'}
          </div>
        )}
      </div>

      <Overlay
        snap={s} engine={engine} total={total} collected={collected.size} watching={watching}
        onRestart={onRestart} onLeaderboard={onLeaderboard}
        clearComplete={completedClearRound === game.round}
      />
    </div>
  );
}

// 보기 선택은 화면(브라우저)마다 기억한다. 저장소를 못 쓰면 쿼터뷰로 시작
function loadView() {
  try { return localStorage.getItem('tob.view') === 'camera' ? 'camera' : 'quarter'; } catch { return 'quarter'; }
}
function saveView(view) {
  try { localStorage.setItem('tob.view', view); } catch { /* 저장 안 됨 */ }
}

// 두근두근 소리: 가까울수록 빠르고 크게
function useHeartbeatSound(k) {
  const kRef = useRef(k);
  kRef.current = k;
  useEffect(() => {
    let timer;
    const loop = () => {
      const v = kRef.current;
      if (v > 0) playHeartbeat(v);
      timer = setTimeout(loop, v > 0 ? 60000 / (70 + 90 * v) : 300);
    };
    loop();
    return () => clearTimeout(timer);
  }, []);
}

// 서버 단계 변화만 소리로 표현한다. 같은 interactions를 QuarterView에 전달해 지붕 램프도 0~3단계로 켠다.
// 위치·체류 시간·획득 판정은 계산하지 않는다.
function useTreatZones(s) {
  const tracker = useRef(createTreatEventTracker());
  const interactions = s?.interactions;
  useEffect(() => {
    if (!s?.connected) { tracker.current.reset(); return; }
    for (const event of tracker.current.update(interactions)) {
      if (s?.game?.s !== 'run') continue;
      playVoice('pumpkin_tot', 0, event.voice);
      playSfx(`treat_light_${event.stage}`);  // 불빛이 하나 켜질 때마다 도 · 미 · 솔
      if (event.completed) playSfx('treat_done');
    }
  }, [interactions, s?.connected, s?.game?.s]);
  // Compatibility with older server completion events; never estimate stages locally.
  useEffect(() => {
    if (interactions?.status !== 'authoritative' && s?.connected && s?.game?.s === 'run' && s?.treatHit) playSfx('treat_done');
  }, [s?.treatHit?.n]);
}

// 피격: "뽀잉" + 부우 "부!" + 화면 흔들림
function useHitShake(hit) {
  const [shake, setShake] = useState(false);
  useEffect(() => {
    if (!hit) return undefined;
    playSfx('hit_boing');
    playVoice('boo_gotcha');
    setShake(true);
    const t = setTimeout(() => setShake(false), 500);
    return () => clearTimeout(t);
  }, [hit?.n]);
  return shake;
}

// 레벨별 추적 배경음 (부우가 쫓아오는 동안): Lv1·2 / Lv3 / Lv4·5. 그 밖의 게임 진행 중은 patrol_sneaky
function chaseBgm(lv) {
  if (lv <= 2) return 'chase_lv1';
  if (lv === 3) return 'chase_lv3';
  return 'chase_lv4';
}

// 레벨별 순찰 곡 빠르기: Lv1 ×1.00 → Lv5 ×1.20 (레벨이 오를수록 조금씩 빨라진다)
function patrolSpeed(lv) {
  return 1 + (lv - 1) * 0.05;
}

// 째깍이 나오던 중이었으면 끊긴 자리부터 이어서 튼다 (일시정지·모래시계가 풀릴 때)
//   30초 째깍은 30 → 14초, 13초 째깍은 13 → 0초 동안 나온다 (useGameSounds의 '남은 시간' 참고)
function resumeTick(remaining) {
  if (remaining == null) return;
  if (remaining <= 13) playTick(13 - remaining);
  else if (remaining <= 30) playTick(30 - remaining);
}

// 게임 상황이 바뀌는 순간에 배경음·효과음·목소리를 낸다 (음원: public/assets/sounds/, 설명: CREDITS.md)
function useGameSounds(s, remaining) {
  const prev = useRef({});
  const game = s?.game?.s ?? 'ready';
  const reason = s?.game?.r;
  const bs = s?.hud?.bs ?? 'patrol';
  const dash = s?.hud?.dash === true;  // 부우 돌진 중 (Lv5, 서버가 알려 준다. 부우 상태는 수색으로 온다)
  const candies = s?.collected?.length ?? 0;
  const gateOpen = s?.gate?.op != null;
  const cctv = s?.hud?.cc ?? 0;
  const wall = s?.wall ?? false;
  const frozen = s?.interactions?.effects?.boo_frozen === true;  // 모래시계 효과 중 (서버 상태)
  const cloaked = s?.interactions?.effects?.pumpkin_cloaked === true;  // 투명망토 효과 중 (서버 상태)
  const held = (s?.interactions?.items ?? []).filter((item) => item.held).length;  // 먹고 아직 안 쓴 아이템 수
  const lv = s?.session?.lv ?? 1;

  // 조금 뒤에 낼 소리 예약 (게임이 끝나거나 화면을 나가면 취소)
  const timers = useRef([]);
  // 부우 상태 소리(의심·추적·수색)와 펌킨 "휴우~"는 3초에 한 번만 (소리 길이 약 1.5초 + 쉬는 시간 1.5초)
  //   실물에서 인식이 깜빡이면 상태가 짧게 오가서 같은 소리가 계속 반복됐다. 배경음 바꾸기는 막지 않는다
  const stateSoundAt = useRef(-Infinity);
  const stateSoundOk = () => {
    const now = performance.now();
    if (now - stateSoundAt.current < 3000) return false;
    stateSoundAt.current = now;
    return true;
  };
  const later = (ms, play) => timers.current.push(setTimeout(play, ms));
  const stopAll = () => {
    timers.current.forEach(clearTimeout);
    timers.current = [];
    stopGameSounds();
  };

  // 게임 중에 화면을 나가면 효과음·목소리·예약을 모두 끈다
  useEffect(() => {
    return () => stopAll();
  }, []);

  // 의존성 배열 없음: 화면이 갱신될 때마다 이전 값(prev)과 비교해서, 바뀐 순간에만 소리를 낸다
  useEffect(() => {
    const p = prev.current;
    prev.current = { game, bs, dash, candies, gateOpen, cctv, wall, remaining, frozen, cloaked, held };
    if (p.game == null) {
      // 화면에 처음 들어왔을 때는 이미 지난 일에 소리를 내지 않는다. 진행 중인 판이면 배경음만 맞춘다
      if (game === 'run') {
        if (bs === 'chase') playBgm(chaseBgm(lv));
        else playBgm('patrol_sneaky', patrolSpeed(lv));
      }
      return;
    }

    // 시작·끝
    if (game !== p.game) {
      if (game === 'clear' || game === 'over') stopAll();  // 게임 중 소리(째깍, 문 열림, 대사, 예약)를 끄고 끝 소리만
      // 일시정지: 게임 중 소리(째깍, 대사, 예약)는 끄고, 배경음은 소리만 줄인다 (재개하면 곡이 이어진다)
      if (game === 'paused') {
        stopAll();
        setBgmPaused(true);
      }
      // 시작하거나 일시정지에서 돌아올 때: 부우가 쫓아오는 중이면 추격 곡, 아니면 순찰 곡
      //   일시정지 전과 같은 곡이면 playBgm은 아무것도 하지 않는다 (줄여 둔 곡이 그대로 남아 있다)
      if (game === 'run') {
        if (bs === 'chase') playBgm(chaseBgm(lv));
        else playBgm('patrol_sneaky', patrolSpeed(lv));
      }
      // 일시정지에서 돌아올 때
      if (game === 'run' && p.game === 'paused') {
        // 줄여 둔 배경음을 되돌린다 (곡이 멈춘 자리에서 이어진다)
        setBgmPaused(false);
        resumeTick(remaining);
      }
      if (game === 'clear') {
        playSfx('clear_fanfare');
        playBgm('clear_party');  // 결과·리더보드 화면까지 이어서 나온다
        later(2000, () => playVoice('boo_ending'));
      }
      if (game === 'over') {
        stopBgm();
        if (reason === 'timeout') {
          // 시간 초과: 자정 종소리만 (종이 이미 "끝"을 알려서 게임오버 효과음은 내지 않는다)
          playSfx('midnight_gong');
          later(6500, () => playBgm('over_oops'));  // 종소리가 잦아들 무렵 결과 화면 배경음
        } else {
          if (reason === 'caught') playVoice('boo_no_candy');
          later(1500, () => playSfx('game_over'));
          later(4000, () => playBgm('over_oops'));  // 게임오버 효과음이 끝난 뒤 결과 화면 배경음
        }
      }
    }

    if (game === 'run') {
      // 부우 상태가 바뀔 때
      if (bs !== p.bs) {
        if (bs === 'suspect' && p.bs === 'patrol' && stateSoundOk()) playVoice('boo_huh');
        if (bs === 'chase') {
          if (stateSoundOk()) {
            playSfx('chase_alert');
            // 추적 대사 4가지 중 하나를 무작위로: 0 = "뿌우우우우"(boo_angry), 1~3 = 먹지말라고 · 돌진 녹음 2 · 돌진 녹음 4(boo_chase_1~3)
            const pick = Math.floor(Math.random() * 4);
            later(300, () => {
              if (pick === 0) playVoice('boo_angry');
              else playVoice('boo_chase', 0, pick);  // pick 번째 파일 (boo_chase_1~3)
            });
          }
          playBgm(chaseBgm(lv));  // 의심 게이지가 차서 쫓아오는 동안
        }
        if (bs === 'search' && !dash && stateSoundOk()) playVoice('boo_hmm');  // 돌진으로 시작한 수색은 아래 돌진 소리만
        // 따돌림: 추적·수색이 끝나고 복귀(return)나 순찰로 돌아갈 때
        if ((bs === 'patrol' || bs === 'return') && (p.bs === 'chase' || p.bs === 'search')) {
          if (stateSoundOk()) playVoice('pumpkin_phew');
          playBgm('patrol_sneaky', patrolSpeed(lv));
        }
      }
      // 돌진이 시작된 순간: "빠라바라바라밤" + 대사 (녹음 3개 중 하나)
      if (dash && !p.dash) playVoice('boo_dash');
      // 감시 호박등(CCTV)에 들킨 순간 (계속 비추는 동안은 다시 울리지 않음)
      if (cctv && !p.cctv) playSfx('cctv_alert');
      // 벽에 막힌 순간 "꽁! 뵤옹" (계속 밀고 있는 동안은 다시 울리지 않음)
      if (wall && !p.wall) playSfx('wall_bump');
      // 사탕 획득
      if (candies > p.candies) playSfx('candy_get');
      // 아이템(모래시계·투명망토)을 먹은 순간
      if (held > p.held) playSfx('item_get');
      // 모래시계: 쓴 순간과 효과가 끝난 순간
      //   시간이 멈추는 동안은 째깍도 멈추고, 풀리면 남은 시간에 맞는 자리부터 이어서 튼다
      if (frozen && !p.frozen) {
        playSfx('hourglass_start');
        stopTick();
      }
      if (!frozen && p.frozen) {
        playSfx('hourglass_end');
        resumeTick(remaining);
      }
      // 투명망토: 쓴 순간과 효과가 끝난 순간
      if (cloaked && !p.cloaked) playSfx('invisible_on');
      if (!cloaked && p.cloaked) playSfx('invisible_off');
      // 사탕을 다 모아 문이 열림
      if (gateOpen && !p.gateOpen) {
        playSfx('gate_open');
        later(1500, () => playVoice('boo_gate'));
      }
      // 남은 시간 30초, 13초에 째깍 (파일이 16초라 두 번이면 끝까지 이어진다)
      if (remaining != null && p.remaining != null) {
        if (p.remaining > 30 && remaining <= 30) playTick();
        if (p.remaining > 13 && remaining <= 13) playTick();
      }
    }
  });
}

// mock 전용: 부우 판단 로직이 붙기 전에 HUD를 미리 보는 버튼 (서버 /api/debug/hud에 값을 넣는다)
function HudPreview({ session, pose, interactions }) {
  const [error, setError] = useState('');
  const webcam = async (id, detected) => {
    const response = await fetch('/api/debug/webcam', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id, detected, round: interactions?.round, ...(detected && pose ? { target: { x: pose[0], y: pose[1] } } : {}) }) });
    setError(response.ok ? '' : '모의 웹캠 입력을 적용하지 못했습니다.');
  };
  const send = (body) => (e) => {
    e.currentTarget.blur();  // 포커스가 남으면 Enter·Space가 버튼을 다시 누른다
    fetch('/api/debug/hud', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  };
  return (
    <div className="pr-preview">
      <b>HUD 미리보기 (mock)</b>
      <button type="button" onClick={send({ sg: 0.3, bs: 'suspect' })}>의심 30%</button>
      <button type="button" onClick={send({ sg: 0.7, bs: 'suspect' })}>의심 70%</button>
      <button type="button" onClick={send({ sg: 1, bs: 'chase' })}>추적</button>
      <button type="button" onClick={send({ sg: 0.4, bs: 'search' })}>수색</button>
      <button type="button" onClick={send({ sg: 0, bs: 'patrol' })}>순찰(해제)</button>
      {(session.artZones?.webcam ?? []).map(zone => {
        const detected = interactions?.webcams?.find(item => item.id === zone.id)?.detected === true;
        return <button key={zone.id} type="button" disabled={!pose} aria-pressed={detected}
          onClick={event => { event.currentTarget.blur(); webcam(zone.id, !detected); }}>
          {zone.id} {detected ? '해제' : '모의 감지'}
        </button>;
      })}
      {(session.artZones?.webcam?.length ?? 0) > 0 && <small>모의 입력 · 실제 웹캠/부우 추적 미연결</small>}
      {error && <small role="alert">{error}</small>}
      <button type="button" className="danger" onClick={send({ hit: true })}>피격</button>
    </div>
  );
}

// 사탕을 다 모으면 대기 없이 탈출존으로 이동한다.
function GateHint() {
  const text = '🚪 탈출할 준비가 됐다! 탈출존으로 이동하자';
  return (
    <div className="pr-gatehint">
      {text}
    </div>
  );
}

function Keys({ mask, pad }) {
  const key = (bit, label) => <span className={mask & bit ? 'on' : ''}>{label}</span>;
  return (
    <div className="pr-keys" title={pad ? `${pad} 연결됨` : undefined}>
      {pad ? <b>🎮</b> : <i />}{key(1, 'W')}<i />{key(2, 'A')}<i />{key(8, 'D')}  {/* 후진(S)은 안내하지 않는다 */}
    </div>
  );
}

// 부우의 눈: 의심 게이지가 차는 동안(suspect)과 추격(chase) 중에 부우 카메라 원본 영상과 감지 상자를 오른쪽에 보여 준다.
// 수색·순찰로 풀리면 잠깐 뒤에 숨긴다.
// 들킨 순간 첫 프레임을 기다리지 않게 게임 중에는 영상을 계속 받고 창만 보였다 숨긴다.
function BooCam({ running, bs, det, cloaked }) {
  const canvasRef = useRef(null);
  const detRef = useRef(det);
  detRef.current = det;
  const want = running && !cloaked && (bs === 'suspect' || bs === 'chase');
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (want) { setShown(true); return undefined; }
    if (!running || cloaked) { setShown(false); return undefined; }
    const t = setTimeout(() => setShown(false), 700);
    return () => clearTimeout(t);
  }, [want, bs, running, cloaked]);

  const stats = useVideoFeed('boo', (bmp) => {
    const c = canvasRef.current;
    if (!c) return;
    if (c.width !== bmp.width || c.height !== bmp.height) { c.width = bmp.width; c.height = bmp.height; }  // 원본 비율 그대로
    const g = c.getContext('2d');
    g.drawImage(bmp, 0, 0);
    const b = detRef.current;
    if (b) {
      const [cx, cy, w, h] = [b[0] * c.width, b[1] * c.height, b[2] * c.width, b[3] * c.height];
      g.strokeStyle = '#ff3b4e';
      g.lineWidth = Math.max(3, c.width / 160);
      g.strokeRect(cx - w / 2, cy - h / 2, w, h);
    }
  }, running);

  return (
    <div className={`pr-boocam ${shown ? 'on' : ''}`} aria-hidden={!shown}>
      <div className="pr-boocam-head"><i />REC · 부우의 눈</div>
      <canvas ref={canvasRef} />
      {!stats.live && <div className="pr-boocam-empty">부우 카메라 연결 중…</div>}
    </div>
  );
}

// 벽 안내: 막힌 동안 계속 보이고, 풀리면 잠깐 뒤에 사라진다 (막혔다 풀렸다 할 때 깜빡이지 않게)
function WallHint({ on }) {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (on) { setShown(true); return undefined; }
    const t = setTimeout(() => setShown(false), 700);
    return () => clearTimeout(t);
  }, [on]);
  return shown ? <div className="pr-wall">으앗, 벽이다! 다른 길로 도망가자 👻</div> : null;
}

function Toast({ toast }) {
  const [shown, setShown] = useState(null);
  useEffect(() => {
    if (!toast) return undefined;
    setShown(toast);
    const t = setTimeout(() => setShown(null), 3000);
    return () => clearTimeout(t);
  }, [toast?.n]);
  return (
    <FadeOut show={!!shown}>
      {shown && <div key={shown.n} className="pr-toast">{shown.text}</div>}
    </FadeOut>
  );
}

// 상단 바 아래 알림이 사라질 때 바로 지우지 않고 0.3초 동안 접히며 사라지게 한다.
// 그동안 아래 알림들이 부드럽게 위로 올라온다. wide = 한 줄을 다 쓰는 알림(탈출 안내)
function FadeOut({ show, wide = false, children }) {
  const [gone, setGone] = useState(!show);   // 사라지는 연출까지 다 끝났는지
  const lastChildren = useRef(children);     // 사라지는 동안 보여 줄 마지막 내용
  if (show) lastChildren.current = children;
  useEffect(() => {
    if (show) {
      setGone(false);
      return undefined;
    }
    const t = setTimeout(() => setGone(true), 300);
    return () => clearTimeout(t);
  }, [show]);
  if (!show && gone) return null;
  return (
    <div className={`pr-fade${wide ? ' wide' : ''}${show ? '' : ' out'}`}>
      {show ? children : lastChildren.current}
    </div>
  );
}

function Overlay({ snap, engine, total, collected, watching, onRestart, onLeaderboard, clearComplete }) {
  const [nickname, setNickname] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(null);
  const [savedRecord, setSavedRecord] = useState(null);
  const game = snap?.game ?? { s: 'ready' };
  const session = snap?.session;
  const resultContextRef = useRef(null), resultAliveRef = useRef(true);
  resultContextRef.current = { engine, round: game.round, state: game.s };
  useEffect(() => {
    resultAliveRef.current = true;
    return () => { resultAliveRef.current = false; };
  }, []);
  useEffect(() => {
    setSavedRecord(null); setSaving(false); setSaveError(null);
  }, [engine, game.round]);
  useEffect(() => {
    if (!savedRecord || savedRecord.engine !== engine || savedRecord.round !== game.round || game.s !== 'clear') return;
    if (!clearComplete && snap?.exitClear?.startedAt != null) return;
    // The record was already saved. Only navigation waits for the final visual
    // frame; recovered results have no transient celebration to wait for.
    setSavedRecord(null);
    onLeaderboard({ lv: savedRecord.lv, id: savedRecord.id });
  }, [savedRecord, engine, game.round, game.s, clearComplete, snap?.exitClear?.startedAt, onLeaderboard]);
  // 시작 버튼(또는 Enter)을 누르면 3 → 2 → 1 → 시작
  const [count, setCount] = useState(null);
  const [armed, setArmed] = useState(false);
  // 펌킨·부우가 모두 시작 준비(start_ready)를 마쳤다고 서버가 알려 줘야(notReady === null) 시작 버튼을 보여 준다
  const canStart = game.s === 'ready' && !!snap?.connected && !snap?.error && !watching && snap?.notReady === null;
  // 카운트다운 중에 준비가 풀리면(로봇 복귀 등) 멈추고 다시 버튼을 기다린다
  useEffect(() => {
    if (!canStart) setArmed(false);
  }, [canStart]);
  useEffect(() => {
    if (!armed) { setCount(null); return; }
    setCount(3);
    const id = setInterval(() => setCount((n) => Math.max(n - 1, 0)), 1000);
    return () => clearInterval(id);
  }, [armed]);
  useEffect(() => {
    if (count !== 0) return undefined;
    engine?.sendStart();
    const id = setTimeout(() => setArmed(false), 3000);  // 거절되면 다시 시작 버튼으로
    return () => clearTimeout(id);
  }, [count]);
  useEffect(() => {
    const onKey = (e) => {
      if (e.code === 'Enter' && !e.repeat && canStart && !armed) setArmed(true);
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [canStart, armed]);
  // 카운트다운 소리: 3·2·1은 "띵", START!는 높고 긴 "띵~"
  useEffect(() => {
    if (count != null) playDing(count === 0);
  }, [count]);

  // Keep START visible briefly after the server starts the round; input and
  // the authoritative timer begin immediately, without an extra countdown.
  const previousPhase = useRef(game.s);
  const [showStart, setShowStart] = useState(false);
  useEffect(() => {
    const starting = previousPhase.current === 'ready' && game.s === 'run' && !watching;
    previousPhase.current = game.s;
    setShowStart(starting);
    if (!starting) return undefined;
    const id = setTimeout(() => setShowStart(false), 700);
    return () => clearTimeout(id);
  }, [game.s, watching]);

  // 일시정지: ESC = 일시정지 / 재개. 재개는 3 → 2 → 1 카운트다운 뒤에 보낸다
  const [resumeCount, setResumeCount] = useState(null);
  const canPause = !!snap?.connected && !snap?.error && !watching;
  const startResume = () => setResumeCount((n) => n ?? 3);
  useEffect(() => {
    const onKey = (e) => {
      if (e.code !== 'Escape' || e.repeat || !canPause) return;
      if (game.s === 'run') engine?.sendPause();
      else if (game.s === 'paused') startResume();
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [canPause, game.s, engine]);
  useEffect(() => {
    if (game.s !== 'paused') setResumeCount(null);
  }, [game.s]);
  useEffect(() => {
    if (resumeCount == null) return undefined;
    playDing(resumeCount === 0);
    if (resumeCount === 0) {
      engine?.sendResume();
      const id = setTimeout(() => setResumeCount(null), 1500);  // 거절되면 다시 일시정지 메뉴로
      return () => clearTimeout(id);
    }
    const id = setTimeout(() => setResumeCount(resumeCount - 1), 1000);
    return () => clearTimeout(id);
  }, [resumeCount]);
  // 종료: 기록 없이 회차를 초기화하고 처음 화면으로
  const quit = async () => {
    await fetch('/api/game/reset', { method: 'POST' }).catch(() => {});
    onRestart();
  };

  if (snap?.error) {
    return (
      <div className="pr-overlay">
        <div><h1>준비 중</h1><p>{snap.error}</p><button type="button" className="pr-button" onClick={onRestart}>레벨 선택으로</button></div>
      </div>
    );
  }

  if (watching) return <WatchOverlay game={game} session={session} exitClear={snap?.exitClear} total={total} collected={collected} onLeave={onRestart} />;

  if (game.s === 'ready' || (game.s === 'run' && showStart)) {
    const status = game.s === 'run' ? null : !snap?.connected ? '서버 연결 중…'
      : snap?.notReady === undefined ? '로봇 상태 확인 중…' : snap.notReady;
    // 두 로봇이 준비를 마쳤으면 시작 버튼(또는 Enter)을 기다린다
    const onStart = canStart && !armed ? () => setArmed(true) : null;
    return <ReadyOverlay session={session} total={total} count={game.s === 'run' ? 0 : count} status={status} onStart={onStart} readySessionKey={game.round} />;
  }

  if (game.s === 'paused') {
    return (
      <div className="pr-overlay">
        <div>
          <h1>일시정지</h1>
          {resumeCount != null ? (
            <div className="pr-countdown">{resumeCount > 0 ? resumeCount : 'GO!'}</div>
          ) : (
            <>
              <p className="pr-small">ESC 또는 재개를 누르면 3초 뒤에 이어서 진행합니다</p>
              <div className="pr-pause-actions">
                <button type="button" className="pr-button" onClick={startResume}>재개</button>
                <button type="button" className="pr-button secondary" onClick={quit}>종료</button>
              </div>
            </>
          )}
        </div>
      </div>
    );
  }

  if (game.s === 'over') {
    return <GameOverOverlay reason={game.r} collected={collected} total={total} onLeave={quit} />;
  }

  if (game.s === 'clear') {
    const submit = async (e) => {
      e.preventDefault();
      const name = nickname.trim();
      if (!name) return;
      const submission = { engine, round: game.round };
      const current = () => resultAliveRef.current && resultContextRef.current?.engine === submission.engine
        && resultContextRef.current.round === submission.round && resultContextRef.current.state === 'clear';
      setSaving(true); setSaveError(null);
      try {
        const r = await fetch('/api/records', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ nickname: name }),
        });
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail ?? `저장 실패 (${r.status})`);
        if (current()) setSavedRecord({ ...submission, lv: body.lv, id: body.id });
      } catch (err) {
        if (!current()) return;
        setSaveError(err.message);
        setSaving(false);
      }
    };
    return (
      <ClearOverlay session={session} elapsed={game.el ?? 0} collected={collected} total={total} startedAt={snap?.exitClear?.startedAt}>
        <form className="pr-clear-nickname" onSubmit={submit}>
          <label htmlFor="pr-clear-nickname">리더보드에 이름을 남겨주세요</label>
          <div className="pr-clear-nickname-row">
            <div className="pr-clear-field">
              <span aria-hidden="true">닉네임</span>
              <input id="pr-clear-nickname" autoFocus maxLength={12} placeholder="최대 12자" value={nickname}
                onChange={(e) => setNickname(e.target.value)} disabled={saving} />
              <small aria-hidden="true">{nickname.length} / 12</small>
            </div>
            <button type="submit" className="pr-clear-button" disabled={saving || !nickname.trim()}>
              {saving ? '저장 중…' : '기록 저장'}<span aria-hidden="true">→</span>
            </button>
          </div>
        </form>
        {saveError && <p className="pr-clear-notice error" role="alert">{saveError}</p>}
        {savedRecord && <p className="pr-clear-notice" role="status">기록 저장 완료 · 축하 연출을 마무리하고 있어요</p>}
      </ClearOverlay>
    );
  }

  return null;
}

// 관전 화면의 안내: 진행 중에는 없음, 끝나면 결과만 (재시작·기록 저장은 플레이어 화면에서)
function WatchOverlay({ game, session, exitClear, total, collected, onLeave }) {
  const leave = <button type="button" className="pr-button" onClick={onLeave}>직접 플레이하러 가기</button>;
  if (game.s === 'ready') {
    return (
      <div className="pr-overlay">
        <div>
          <h1>👀 관전 모드</h1>
          <p>게임이 끝났어요. 다음 판이 시작되면 이 화면에서 이어서 볼 수 있어요.</p>
          {leave}
        </div>
      </div>
    );
  }
  if (game.s === 'paused') {
    return (
      <div className="pr-overlay">
        <div>
          <h1>일시정지</h1>
          <p className="pr-small">관전 중 · 플레이어가 재개하면 이어서 볼 수 있어요</p>
          {leave}
        </div>
      </div>
    );
  }
  if (game.s === 'over') {
    return <GameOverOverlay reason={game.r} collected={collected} total={total} watching onLeave={onLeave} />;
  }
  if (game.s === 'clear') {
    return <ClearOverlay session={session} elapsed={game.el ?? 0} collected={collected} total={total} startedAt={exitClear?.startedAt}>
      <p className="pr-clear-notice">관전 중 · 플레이어가 다음 판을 준비하고 있어요</p>
      <button type="button" className="pr-clear-button" onClick={onLeave}>직접 플레이하러 가기<span aria-hidden="true">→</span></button>
    </ClearOverlay>;
  }

  return null;
}
