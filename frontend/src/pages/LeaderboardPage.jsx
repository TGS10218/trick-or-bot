// 클리어 기록 순위 화면(/api/leaderboard). 방금 저장한 기록을 강조하고, 줄 오른쪽 "보기" 버튼으로 그 판의 리플레이를 연다.
// "비교" 버튼으로 기준 기록을 고른 뒤 다른 줄의 "비교"를 누르면 두 판을 한 지도에 겹쳐 본다 (방금 저장한 내 기록이 있으면 기준으로 미리 골라 둔다).

import React, { useEffect, useState } from 'react';
import Panel from '../components/Panel.jsx';
import { levels } from '../data/levels.js';
import { replayAction } from '../game/replayView.js';

// 클리어 기록 순위 (빠른 순). highlightId = 방금 저장한 기록
export default function LeaderboardPage({ lv, highlightId, onHome, onReplay, onCompare }) {
  const [rows, setRows] = useState(null);
  const [pick, setPick] = useState(null);                    // 비교 기준으로 고른 줄
  const [error, setError] = useState(null);
  const level = levels.find((l) => l.id === lv);

  useEffect(() => {
    fetch(`/api/leaderboard?lv=${lv}&limit=10&replay=1`)   // replay=1: 줄마다 리플레이 상태를 받는다
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`불러오기 실패 (${r.status})`))))
      .then((body) => {
        setRows(body.records);
        setPick(body.records.find((r) => r.id === highlightId && r.replay === 'ready') ?? null);   // 내 기록이 있으면 기준으로 미리 고른다
      })
      .catch((e) => setError(e.message));
  }, [lv]);

  const target = (r) => ({ id: r.id, lv, nickname: r.nickname, time: r.time });
  const compareFor = (r) => {                               // 줄의 "비교" 버튼 동작 (리플레이가 열리는 줄만)
    if (!onCompare || r.replay !== 'ready') return null;
    if (!pick) return { label: '비교', title: '이 기록을 비교 기준으로 고르기', onClick: () => setPick(r) };
    if (pick.id === r.id) return { label: '기준 ✓', on: true, title: '비교 기준 해제', onClick: () => setPick(null) };
    return { label: '비교', title: `${pick.nickname} 기록과 한 지도에 겹쳐 보기`, onClick: () => onCompare(target(pick), target(r)) };
  };
  const readyCount = rows ? rows.filter((r) => r.replay === 'ready').length : 0;
  const fmt = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0')}`;

  return (
    <main className="page leaderboard">
      <Panel title={`LEADERBOARD · LEVEL ${lv} ${level?.name ?? ''}`} className="leaderboard-panel">
        {error && <p className="muted">{error}</p>}
        {!rows && !error && <p className="muted">불러오는 중…</p>}
        {rows && rows.length === 0 && <p className="muted">아직 기록이 없습니다.</p>}
        {rows && rows.length > 0 && (
          <ol className="leaderboard-list">
            {rows.map((r) => (
              <li key={r.id} className={r.id === highlightId ? 'me' : ''}>
                <span className="lb-rank">{r.rank}</span>
                <span className="lb-name">{r.nickname}{r.id === highlightId ? ' (나)' : ''}</span>
                <span className="lb-time">{fmt(r.time)}</span>
                <ReplayButton row={r} compare={compareFor(r)} onOpen={() => onReplay?.(target(r))} />
              </li>
            ))}
          </ol>
        )}
        {onCompare && readyCount >= 2 && (
          <p className="muted lb-hint">
            {pick ? `비교 기준: ${pick.nickname} — 비교할 상대 줄의 "비교"를 누르세요 (기준 ✓를 누르면 해제).` : '두 기록을 한 지도에 겹쳐 보려면 줄의 "비교"로 기준을 먼저 고르세요.'}
          </p>
        )}
        {rows && highlightId != null && !rows.some((r) => r.id === highlightId) && (
          <p className="muted">내 기록은 10위 밖입니다.</p>
        )}
        <div className="home-action-row">
          <span className="muted">기록은 클리어 시간 기준 빠른 순</span>
          <button type="button" className="primary-button" onClick={onHome}>레벨 선택으로 →</button>
        </div>
      </Panel>
    </main>
  );
}

// 줄 오른쪽 "보기" 버튼. 항상 보이고, 리플레이가 있을 때만 켜진다. 열 수 없으면 이유를 버튼 옆에 적는다
function ReplayButton({ row, compare, onOpen }) {
  const action = replayAction(row);
  return (
    <span className="lb-replay">
      {row.mock && <span className="lb-mock" title="로봇 없이 시험으로 한 판">시험</span>}
      {action.note && <span className="lb-why">{action.note}</span>}
      {compare && (
        <button type="button" className={`lb-compare${compare.on ? ' on' : ''}`} title={compare.title} aria-pressed={!!compare.on}
          aria-label={`${row.nickname} ${compare.title}`} onClick={compare.onClick}>{compare.label}</button>
      )}
      <button type="button" className={`lb-play ${action.enabled ? '' : 'off'}`} disabled={!action.enabled}
        title={action.title} aria-label={`${row.nickname} ${action.title}`} onClick={onOpen}>
        {action.label}
      </button>
    </span>
  );
}
