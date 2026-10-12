import React, { useEffect, useState } from 'react';
import QuarterView from './QuarterView.jsx';
import ArtPropPreview from './ArtPropPreview.jsx';
import { LEVEL_THEMES } from './levelThemes.js';
import { playSfx, playVoice, stopGameSounds, unlockAudio } from './audio.js';
import './artPreview.css';

// No GameEngine, sockets, key handlers or write API calls in this preview.
// Uses disposable, loader-generated data; theme selection never changes session.lv.
export default function ArtPreview() {
  const params = new URLSearchParams(location.search);
  const initialTheme = Number(params.get('theme')) || 1;
  const [theme, setTheme] = useState(LEVEL_THEMES[initialTheme] ? initialTheme : 1);
  const [snapshot, setSnapshot] = useState(null), [error, setError] = useState('');
  const [mode, setMode] = useState('map'), [camera, setCamera] = useState(params.get('camera') === 'follow' ? 'follow' : 'overview');
  const [viewpoint, setViewpoint] = useState(['exit', 'treat', 'webcam'].includes(params.get('view')) ? params.get('view') : 'start');
  const [collected, setCollected] = useState([]), [exitEnabled, setExitEnabled] = useState(false);
  const [frozen, setFrozen] = useState(false);
  const [artStage, setArtStage] = useState(0), [artDetected, setArtDetected] = useState(false);
  const [markers, setMarkers] = useState(true);
  useEffect(() => () => stopGameSounds(), []);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/art-preview/session.json', { signal: controller.signal, cache: 'no-store' })
      .then(response => { if (!response.ok) throw new Error('스냅샷이 없습니다. frontend에서 npm run art:prepare를 실행해 주세요.'); return response.json(); })
      .then(data => { if (data.previewOnly !== true || !data.session?.map) throw new Error('아트 미리보기 스냅샷 형식이 아닙니다.'); setSnapshot(data); })
      .catch(err => { if (err.name !== 'AbortError') setError(err.message); });
    return () => controller.abort();
  }, []);
  const selectTheme = id => {
    setTheme(id); setArtStage(0); setArtDetected(false); setViewpoint('start'); stopGameSounds();
    const url = new URL(location.href); url.searchParams.set('theme', String(id)); history.replaceState(null, '', url);
  };
  const toggleCandy = id => setCollected(ids => ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id]);
  const current = snapshot?.levels?.find(item => item.session.lv === theme) ?? snapshot;
  const session = current?.session;
  const treat = session?.artZones?.treat?.[0], webcam = session?.artZones?.webcam?.[0];
  // Disconnected camera specimen derived from the real session, never a new
  // spawn point or a pose sent to the game/robot.
  const previewPose = session && viewpoint === 'exit'
    ? [session.gate.x, session.gate.y, current.pose[2]]
    : treat && viewpoint === 'treat' ? [treat.position.x, treat.position.y, 0] : current?.pose;
  const cameraFocus = webcam && viewpoint === 'webcam' ? [webcam.position.x, webcam.position.y] : undefined;
  const artZonePreview = {
    treat: (session?.artZones?.treat ?? []).map(zone => ({ id: zone.id, stage: artStage })),
    webcam: (session?.artZones?.webcam ?? []).map(zone => ({ id: zone.id, detected: artDetected })),
  };
  const selectArtStage = stage => {
    if (stage === artStage) return;
    unlockAudio();
    if (stage > artStage) playVoice('pumpkin_tot');
    if (stage === 3) playSfx('clear_fanfare');
    setArtStage(stage);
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
        <label>카메라<select value={camera} onChange={event => setCamera(event.target.value)}><option value="overview">전체 맵 · 고정 시점</option><option value="follow">실제 플레이 시점</option></select></label>
        {camera === 'follow' && <label>미리보기 위치<select value={viewpoint} onChange={event => setViewpoint(event.target.value)}><option value="start">시작 위치</option><option value="exit">탈출존 주변</option>{treat && <option value="treat">트릿 발판</option>}{webcam && <option value="webcam">웹캠 받침</option>}</select></label>}
        {(treat || webcam) && <>
          <label><input type="checkbox" checked={markers} onChange={event => setMarkers(event.target.checked)} /> 배치 좌표 마커</label>
          {treat && <fieldset><legend>트릿 램프 · 수동 아트 샘플</legend>{[0, 1, 2, 3].map(stage => <button key={stage} type="button" aria-pressed={artStage === stage} onClick={() => selectArtStage(stage)}>{stage} / 3</button>)}</fieldset>}
          {webcam && <label><input type="checkbox" checked={artDetected} onChange={event => setArtDetected(event.target.checked)} /> 감지 반응 샘플 (실제 인식 아님)</label>}
          <p>외형만 배치했습니다. 체류·완료·감지·추적 판정을 추가하지 않습니다.</p>
        </>}
        <label><input type="checkbox" checked={frozen} onChange={event => setFrozen(event.target.checked)} /> 장식 애니메이션 정지</label>
        <fieldset><legend>수집 상태 샘플</legend>{session?.candies.map(item => <label key={item.id}><input type="checkbox" checked={collected.includes(item.id)} onChange={() => toggleCandy(item.id)} />{item.id} 획득</label>)}</fieldset>
        <label><input type="checkbox" checked={exitEnabled} onChange={event => setExitEnabled(event.target.checked)} /> 서버 탈출 가능 상태 샘플</label>
        <button type="button" onClick={() => { setCollected([]); setExitEnabled(false); setFrozen(false); setArtStage(0); setArtDetected(false); stopGameSounds(); }}>표시 상태 초기화</button>
      </div>}
      <p className="art-studio__notice">오프라인 아트 미리보기<br />실제 게임·로봇에 연결하지 않습니다.</p>
      <details><summary>공통 설정과 아트 배치</summary><p>실제 YAML과 PGM에서 생성한 스냅샷입니다. 기존 사탕 수집과 즉시 탈출 규칙을 유지합니다.</p><p>레벨 2 집·발판·파수꾼은 공통 설정의 art_zones에서 읽은 장식입니다. 반경과 부채꼴은 외형 범위이며 게임 판정이나 웹캠 보정 값이 아닙니다. 이 화면의 램프·감지 상태는 수동 샘플입니다.</p>{current && <code>{current.source.level}</code>}</details>
    </aside>
    <section className="art-studio__stage" aria-label="아트 미리보기 화면">
      <header><span>THEME {String(theme).padStart(2, '0')}</span><h2>{LEVEL_THEMES[theme].name}</h2><p>{mode === 'map' ? `공통 지도 · 레벨 ${session?.lv ?? '—'} 설정` : '미연결 개체 · 독립 전시'}</p></header>
      {mode === 'map' ? <div className="art-studio__map">
        {session && <QuarterView session={session} pose={previewPose} boo={current.boo} collected={collected}
          gate={{ op: exitEnabled ? 1 : null }} artZonePreview={artZonePreview} debugZones={markers}
          cameraFocus={cameraFocus} themeLevel={theme} cameraMode={camera} frozen={frozen} />}
        {!session && <p role={error ? 'alert' : 'status'}>{error || '공통 지도 불러오는 중…'}</p>}
        <div className="art-studio__caption">{camera === 'overview' ? '동일한 좌표 · 동일한 시점' : '공통 YAML 좌표 · 오프라인 카메라 샘플'}<span>사탕 {collected.length}/{session?.candies.length ?? '—'} · EXIT {exitEnabled ? '활성' : '잠김'}</span></div>
      </div> : <ArtPropPreview themeLevel={theme} />}
    </section>
  </main>;
}
