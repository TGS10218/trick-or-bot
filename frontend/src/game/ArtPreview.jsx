// 로봇·서버 연결 없이 레벨별 3D 아트를 점검하는 개발용 미리보기(?artPreview).

import React, { useEffect, useRef, useState } from 'react';
import QuarterView from './QuarterView.jsx';
import ArtPropPreview from './ArtPropPreview.jsx';
import { LEVEL_THEMES } from './levelThemes.js';
import { BOO_CLIP_BY_STATE } from './booAnimation.js';
import { playSfx, playVoice, stopGameSounds, unlockAudio } from './audio.js';
import './artPreview.css';

const PUMPKIN_ONCE_CLIPS = ['ITEM_COLLECTED', 'CANDY_COLLECTED', 'HIT'];

// No GameEngine, sockets, key handlers or write API calls in this preview.
// Uses disposable, loader-generated data; theme selection never changes session.lv.
export default function ArtPreview() {
  const params = new URLSearchParams(location.search);
  const initialTheme = Number(params.get('theme')) || 1;
  const [theme, setTheme] = useState(LEVEL_THEMES[initialTheme] ? initialTheme : 1);
  const [snapshot, setSnapshot] = useState(null), [error, setError] = useState('');
  const [mode, setMode] = useState('map'), [camera, setCamera] = useState(['follow', 'topdown'].includes(params.get('camera')) ? params.get('camera') : 'overview');
  const [viewpoint, setViewpoint] = useState(['exit', 'treat', 'treat2', 'webcam', 'webcam2', 'hourglass', 'cloak', 'boo'].includes(params.get('view')) ? params.get('view') : 'start');
  const [collected, setCollected] = useState([]), [exitEnabled, setExitEnabled] = useState(false);
  const [frozen, setFrozen] = useState(false);
  const [artStages, setArtStages] = useState({}), [artDetected, setArtDetected] = useState({});
  const [artRound, setArtRound] = useState(0), [itemCollected, setItemCollected] = useState({});
  const [iceSample, setIceSample] = useState(false);
  const [cloakSample, setCloakSample] = useState(false);
  const [markers, setMarkers] = useState(true);
  const initialBooState = params.get('booState') ?? '0';
  const [booStateSample, setBooStateSample] = useState(Object.hasOwn(BOO_CLIP_BY_STATE, initialBooState) ? initialBooState : initialBooState === 'missing' ? 'missing' : 'invalid');
  const initialBooHeading = params.get('booHeading');
  const [booHeading, setBooHeading] = useState(initialBooHeading !== null && Number.isFinite(Number(initialBooHeading)) ? Math.max(-180, Math.min(180, Number(initialBooHeading))) : null);
  const [booVisible, setBooVisible] = useState(true);
  const initialPumpkinState = params.get('pumpkinState') ?? 'IDLE';
  const pumpkinEventId = useRef(0);
  const initialPumpkinEvent = useRef(PUMPKIN_ONCE_CLIPS.includes(initialPumpkinState) ? initialPumpkinState : null);
  const previewStageRef = useRef(null);
  const [pumpkinAssetReady, setPumpkinAssetReady] = useState(false);
  const [pumpkinSample, setPumpkinSample] = useState(() => ({
    moving: initialPumpkinState === 'WALK', generation: 0,
    phase: initialPumpkinState === 'CLEARED' ? 'clear' : initialPumpkinState === 'FAILED' ? 'over' : 'run',
    events: [],
  }));
  const initialPumpkinHeading = params.get('pumpkinHeading');
  const [pumpkinHeading, setPumpkinHeading] = useState(initialPumpkinHeading !== null && Number.isFinite(Number(initialPumpkinHeading)) ? Math.max(-180, Math.min(180, Number(initialPumpkinHeading))) : null);
  const [pumpkinVisible, setPumpkinVisible] = useState(true);
  useEffect(() => () => stopGameSounds(), []);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/art-preview/session.json', { signal: controller.signal, cache: 'no-store' })
      .then(response => { if (!response.ok) throw new Error('스냅샷이 없습니다. frontend에서 npm run art:prepare를 실행해 주세요.'); return response.json(); })
      .then(data => { if (data.previewOnly !== true || !data.session?.map) throw new Error('아트 미리보기 스냅샷 형식이 아닙니다.'); setSnapshot(data); })
      .catch(err => { if (err.name !== 'AbortError') setError(err.message); });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    setPumpkinAssetReady(false);
    if (!snapshot || mode !== 'map') return;
    // Initial single-shot URL samples fire only once the real asset is ready;
    // the game intentionally discards event history while a model is loading.
    const timer = setInterval(() => {
      const assetState = previewStageRef.current?.querySelector('canvas[data-pumpkin-asset]')?.dataset.pumpkinAsset;
      if (assetState === 'fallback') { clearInterval(timer); return; }
      if (assetState !== 'loaded') return;
      setPumpkinAssetReady(true);
      clearInterval(timer);
      if (initialPumpkinEvent.current) {
        const event = { id: ++pumpkinEventId.current, type: initialPumpkinEvent.current };
        initialPumpkinEvent.current = null;
        setPumpkinSample(sample => ({ ...sample, events: [...sample.events, event].slice(-32) }));
      }
    }, 100);
    return () => clearInterval(timer);
  }, [snapshot, theme, camera, mode]);
  const resetBooSample = () => { setBooStateSample('0'); setBooHeading(null); setBooVisible(true); };
  const resetPumpkinSample = () => {
    initialPumpkinEvent.current = null;
    setPumpkinSample(sample => ({ moving: false, phase: 'run', generation: sample.generation + 1, events: [] }));
    setPumpkinHeading(null); setPumpkinVisible(true);
  };
  const playPumpkinSample = clip => {
    initialPumpkinEvent.current = null;
    const event = PUMPKIN_ONCE_CLIPS.includes(clip) ? { id: ++pumpkinEventId.current, type: clip } : null;
    setPumpkinSample(sample => {
      // Manual preview selections start a fresh sample after a result. The
      // real game's controller still locks results until the next round.
      const reset = sample.phase !== 'run';
      const events = reset ? [] : sample.events;
      return {
        ...sample,
        generation: sample.generation + (reset ? 1 : 0),
        phase: clip === 'CLEARED' ? 'clear' : clip === 'FAILED' ? 'over' : 'run',
        moving: clip === 'IDLE' || clip === 'WALK' ? clip === 'WALK' : sample.moving,
        events: event ? [...events, event].slice(-32) : events,
      };
    });
  };
  const selectTheme = id => {
    setTheme(id); setArtStages({}); setArtDetected({}); setItemCollected({}); setIceSample(false); setCloakSample(false); setArtRound(value => value + 1); setViewpoint('start'); stopGameSounds();
    resetBooSample();
    resetPumpkinSample();
    const url = new URL(location.href); url.searchParams.set('theme', String(id)); history.replaceState(null, '', url);
  };
  const toggleCandy = id => setCollected(ids => ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id]);
  const current = snapshot?.levels?.find(item => item.session.lv === theme) ?? snapshot;
  const session = current?.session;
  const treatZones = session?.artZones?.treat ?? [], webcams = session?.artZones?.webcam ?? [];
  const treat = treatZones[viewpoint === 'treat2' ? 1 : 0];
  const webcam = webcams[0], hourglass = session?.items?.find(item => item.kind === 'hourglass');
  const cloak = session?.items?.find(item => item.kind === 'cloak');
  // Disconnected camera specimen derived from the real session, never a new
  // spawn point or a pose sent to the game/robot.
  const basePreviewPose = session && viewpoint === 'exit'
    ? [session.gate.x, session.gate.y, current.pose[2]]
    : treat && ['treat', 'treat2'].includes(viewpoint) ? [treat.position.x, treat.position.y, 0]
    : hourglass && viewpoint === 'hourglass' ? [hourglass.position.x, hourglass.position.y - .42, 0]
    : cloak && viewpoint === 'cloak' ? [cloak.position.x, cloak.position.y - .42, 0] : current?.pose;
  const previewPose = pumpkinVisible && basePreviewPose ? [basePreviewPose[0], basePreviewPose[1], pumpkinHeading === null ? basePreviewPose[2] : pumpkinHeading * Math.PI / 180] : null;
  const displayedPumpkinHeading = pumpkinHeading ?? Math.round((basePreviewPose?.[2] ?? 0) * 180 / Math.PI);
  const focusedWebcam = viewpoint === 'webcam2' ? webcams[1] : viewpoint === 'webcam' ? webcam : null;
  const cameraFocus = viewpoint === 'boo' && current?.boo ? current.boo.slice(0, 2)
    : focusedWebcam ? [focusedWebcam.position.x, focusedWebcam.position.y] : undefined;
  const booSamplePose = booVisible && current?.boo ? [current.boo[0], current.boo[1], booHeading === null ? current.boo[2] : booHeading * Math.PI / 180] : null;
  const booState = booStateSample === 'missing' ? null : booStateSample === 'invalid' ? -1 : Number(booStateSample);
  const displayedBooHeading = booHeading ?? Math.round((current?.boo?.[2] ?? 0) * 180 / Math.PI);
  const artZonePreview = {
    round: `preview-${theme}-${artRound}`, status: 'preview',
    treat: treatZones.map(zone => ({ id: zone.rule_id ?? zone.id, stage: artStages[zone.id] ?? 0, completed: artStages[zone.id] === 3 })),
    webcams: webcams.map(zone => ({ id: zone.id, detected: !cloakSample && artDetected[zone.id] === true })),
    items: (session?.items ?? []).map(item => ({ id: item.id, collected: itemCollected[item.id] === true })),
    effects: { boo_frozen: iceSample, pumpkin_cloaked: cloakSample },
  };
  const selectArtStage = (id, stage) => {
    const previous = artStages[id] ?? 0;
    if (stage === previous) return;
    unlockAudio();
    if (stage > previous) playVoice('pumpkin_tot');
    if (stage === 3) playSfx('treat_done');
    if (stage < previous) setArtRound(value => value + 1);
    setArtStages(current => ({ ...current, [id]: stage }));
  };
  return <main className="art-studio">
    <aside className="art-studio__sidebar">
      <a href="/" className="art-studio__brand">TRICK OR BOT <span>ART STUDIO</span></a>
      <h1>다섯 밤의 할로윈</h1>
      <p className="art-studio__intro">같은 길, 다른 이야기.<br />공통 지도 위에서 다섯 가지 외형을 비교하세요.</p>
      <nav aria-label="아트 테마">
        {Object.values(LEVEL_THEMES).map(item => <button key={item.id} type="button" aria-pressed={theme === item.id} onClick={() => selectTheme(item.id)}>
          <span className="art-studio__swatch" style={{ backgroundColor: `#${item.accent.toString(16).padStart(6, '0')}` }}>{String(item.id).padStart(2, '0')}</span>
          <span>{item.name}</span>
        </button>)}
      </nav>
      <div className="art-studio__tabs" role="group" aria-label="미리보기 종류">
        <button type="button" aria-pressed={mode === 'map'} onClick={() => setMode('map')}>공통 맵</button>
        <button type="button" aria-pressed={mode === 'props'} onClick={() => setMode('props')}>개체 샘플</button>
      </div>
      {mode === 'map' && <div className="art-studio__controls">
        <label>카메라<select value={camera} onChange={event => setCamera(event.target.value)}><option value="overview">전체 맵 · 고정 시점</option><option value="follow">실제 플레이 시점</option><option value="topdown">위에서 보기 · 각도 검증</option></select></label>
        {camera === 'follow' && <label>미리보기 위치<select value={viewpoint} onChange={event => setViewpoint(event.target.value)}><option value="start">시작 위치</option><option value="exit">탈출존 주변</option><option value="boo">부우</option>{treatZones[0] && <option value="treat">오른쪽 트릿 발판</option>}{treatZones[1] && <option value="treat2">왼쪽 트릿 발판</option>}{webcam && <option value="webcam">왼쪽 웹캠 받침</option>}{webcams[1] && <option value="webcam2">오른쪽 웹캠 받침</option>}{hourglass && <option value="hourglass">모래시계</option>}{cloak && <option value="cloak">투명망토</option>}</select></label>}
        <fieldset><legend>펌킨 애니메이션 · 오프라인 수동 샘플</legend>
          {['IDLE', 'WALK'].map(clip => <button key={clip} type="button" aria-pressed={pumpkinSample.phase === 'run' && pumpkinSample.moving === (clip === 'WALK')} onClick={() => playPumpkinSample(clip)}>{clip} · 반복</button>)}
          {PUMPKIN_ONCE_CLIPS.map(clip => <button key={clip} type="button" disabled={!pumpkinAssetReady} onClick={() => playPumpkinSample(clip)}>{clip} · 1회</button>)}
          {[['CLEARED', 'clear'], ['FAILED', 'over']].map(([clip, phase]) => <button key={clip} type="button" aria-pressed={pumpkinSample.phase === phase} onClick={() => playPumpkinSample(clip)}>{clip} · 결과 반복</button>)}
          <label><input type="checkbox" checked={pumpkinVisible} onChange={event => setPumpkinVisible(event.target.checked)} /> 펌킨 표시</label>
          <label>샘플 방향 <input type="range" min="-180" max="180" step="15" style={{ width: '100px' }} value={displayedPumpkinHeading} onChange={event => setPumpkinHeading(Number(event.target.value))} aria-label="펌킨 샘플 방향" /> {displayedPumpkinHeading}°</label>
          <button type="button" onClick={() => setPumpkinHeading(null)}>펌킨 원래 방향</button>
          <button type="button" onClick={resetPumpkinSample}>펌킨 애니메이션 초기화</button>
          <p>WALK는 좌표를 이동하지 않는 제자리 샘플입니다. 단발 동작은 선택한 IDLE/WALK로 돌아옵니다. 결과 동작 중에도 다른 버튼을 눌러 바로 전환할 수 있습니다. 이 버튼은 실제 아이템·사탕 수집 상태를 바꾸지 않습니다.</p>
        </fieldset>
        <fieldset><legend>부우 애니메이션 · 오프라인 수동 샘플</legend>
          {Object.entries(BOO_CLIP_BY_STATE).map(([state, clip]) => <button key={state} type="button" aria-pressed={booStateSample === state} onClick={() => setBooStateSample(state)}>{state} · {clip}</button>)}
          <button type="button" aria-pressed={booStateSample === 'missing'} onClick={() => setBooStateSample('missing')}>입력 없음 · IDLE</button>
          <button type="button" aria-pressed={booStateSample === 'invalid'} onClick={() => setBooStateSample('invalid')}>잘못된 입력 · IDLE</button>
          <label><input type="checkbox" checked={booVisible} onChange={event => setBooVisible(event.target.checked)} /> 부우 표시</label>
          <label>샘플 방향 <input type="range" min="-180" max="180" step="15" style={{ width: '100px' }} value={displayedBooHeading} onChange={event => setBooHeading(Number(event.target.value))} aria-label="부우 샘플 방향" /> {displayedBooHeading}°</label>
          <button type="button" onClick={() => setBooHeading(null)}>원래 방향</button>
          <p>상태와 방향은 이 화면의 부우만 바꿉니다. 부우 시점에서는 카메라만 이동합니다.</p>
        </fieldset>
        {(treat || webcam) && <>
          <label><input type="checkbox" checked={markers} onChange={event => setMarkers(event.target.checked)} /> 배치 좌표 마커</label>
          {treatZones.map(zone => <fieldset key={zone.id}><legend>{zone.rule_id ?? zone.id} 트릿 램프 · 수동 샘플</legend>{[0, 1, 2, 3].map(stage => <button key={stage} type="button" aria-pressed={(artStages[zone.id] ?? 0) === stage} onClick={() => selectArtStage(zone.id, stage)}>{stage} / 3</button>)}</fieldset>)}
          {webcams.map(zone => <label key={zone.id}><input type="checkbox" checked={artDetected[zone.id] === true}
            onChange={event => setArtDetected(current => ({ ...current, [zone.id]: event.target.checked }))} /> {zone.id} 감지 샘플</label>)}
          <p>오프라인 수동 샘플입니다. 실제 게임에서는 서버의 진행·획득 상태를 표시합니다. 웹캠의 실제 인식·부우 추적은 미연결입니다.</p>
        </>}
        {hourglass && <fieldset><legend>모래시계 · 수동 상태 샘플</legend>
          <label><input type="checkbox" checked={itemCollected[hourglass.id] === true} onChange={event => setItemCollected(current => ({ ...current, [hourglass.id]: event.target.checked }))} /> 모래시계 획득 표시</label>
          <label><input type="checkbox" checked={iceSample} onChange={event => setIceSample(event.target.checked)} /> 부우 얼음 표시</label>
        </fieldset>}
        {cloak && <fieldset><legend>투명망토 · 수동 상태 샘플</legend>
          <label><input type="checkbox" checked={itemCollected[cloak.id] === true} onChange={event => setItemCollected(current => ({ ...current, [cloak.id]: event.target.checked }))} /> 망토 획득 표시</label>
          <label><input type="checkbox" checked={cloakSample} onChange={event => setCloakSample(event.target.checked)} /> 펌킨 반투명 표시</label>
        </fieldset>}
        <label><input type="checkbox" checked={frozen} onChange={event => setFrozen(event.target.checked)} /> 캐릭터·장식 애니메이션 정지</label>
        <fieldset><legend>수집 상태 샘플</legend>{session?.candies.map(item => <label key={item.id}><input type="checkbox" checked={collected.includes(item.id)} onChange={() => toggleCandy(item.id)} />{item.id} 획득</label>)}</fieldset>
        <label><input type="checkbox" checked={exitEnabled} onChange={event => setExitEnabled(event.target.checked)} /> 서버 탈출 가능 상태 샘플</label>
        <button type="button" onClick={() => { setCollected([]); setExitEnabled(false); setFrozen(false); setArtStages({}); setArtDetected({}); setItemCollected({}); setIceSample(false); setCloakSample(false); resetBooSample(); resetPumpkinSample(); setArtRound(value => value + 1); stopGameSounds(); }}>표시 상태 초기화</button>
      </div>}
      <p className="art-studio__notice">오프라인 아트 미리보기<br />실제 게임·로봇에 연결하지 않습니다.</p>
      <details><summary>공통 설정과 아트 배치</summary><p>실제 YAML과 PGM에서 생성한 스냅샷입니다. 레벨 2~5는 사탕과 트릿하우스를 모두 완료한 뒤 탈출합니다. 성공 여부는 게임 서버에서 판정합니다.</p><p>집·발판·파수꾼은 공통 설정의 art_zones, 아이템은 items에서 읽습니다. 발판의 rule_id가 서버 트릿 진행과 연결됩니다. FOV는 바닥 표시이며 실제 웹캠 렌즈 보정값이 아닙니다. 이 화면은 API 쓰기·실제 제어 없이 표시만 바꿉니다.</p>{current && <code>{current.source.level}</code>}</details>
    </aside>
    <section ref={previewStageRef} className="art-studio__stage" aria-label="아트 미리보기 화면">
      <header><span>THEME {String(theme).padStart(2, '0')}</span><h2>{LEVEL_THEMES[theme].name}</h2><p>{mode === 'map' ? `공통 지도 · 레벨 ${session?.lv ?? '—'} 설정` : '미연결 개체 · 독립 전시'}</p></header>
      {mode === 'map' ? <div className="art-studio__map">
        {session && <QuarterView session={session} pose={previewPose} boo={booSamplePose} booState={booState} booRound={`preview-${theme}-${artRound}`} collected={collected}
          pumpkinAnimation={{ generation: pumpkinSample.generation, moving: pumpkinSample.moving, events: pumpkinSample.events }} pumpkinGame={{ s: pumpkinSample.phase, round: `preview-${theme}-${artRound}-${pumpkinSample.generation}` }}
          gate={{ op: exitEnabled ? 1 : null }} artZonePreview={artZonePreview} debugZones={markers}
          cameraFocus={cameraFocus} themeLevel={theme} cameraMode={camera} frozen={frozen} interpolateMotion={false} />}
        {!session && <p role={error ? 'alert' : 'status'}>{error || '공통 지도 불러오는 중…'}</p>}
        <div className="art-studio__caption">{camera === 'overview' ? '동일한 좌표 · 동일한 시점' : '공통 YAML 좌표 · 오프라인 카메라 샘플'}<span>사탕 {collected.length}/{session?.candies.length ?? '—'} · EXIT {exitEnabled ? '활성' : '잠김'}</span></div>
      </div> : <ArtPropPreview themeLevel={theme} />}
    </section>
  </main>;
}
