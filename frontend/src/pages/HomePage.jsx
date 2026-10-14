// 레벨 선택 화면. 게임 서버에 설정이 있는 레벨(/api/levels)만 시작할 수 있다.

import React, { useEffect, useState } from "react";
import { levels } from '../data/levels.js';
import Panel from '../components/Panel.jsx';

// 레벨 선택. 게임 서버에 설정이 있는 레벨만 시작할 수 있다 (GET /api/levels)
export default function HomePage({ selectedLevel, onSelectLevel, onOpenPlayer }) {
  const [available, setAvailable] = useState(null);  // 서버에 준비된 레벨 id 목록, null = 확인 중
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/levels', { signal: controller.signal }).then((r) => (r.ok ? r.json() : []))
      .then(setAvailable).catch((error) => { if (error.name !== 'AbortError') setAvailable([]); });
    return () => controller.abort();
  }, []);
  const config = (id) => available?.find((level) => level.id === id);
  const ready = (id) => !!config(id);
  const duration = (id) => {
    const seconds = config(id)?.time;
    return seconds == null ? '--:--' : `${Math.floor(seconds / 60).toString().padStart(2, '0')}:${Math.floor(seconds % 60).toString().padStart(2, '0')}`;
  };
  return (
    <main className="home page">
      <section className="home-hero" aria-label="게임 소개">
        <p className="eyebrow">HALLOWEEN ROBOT ESCAPE EXPERIENCE</p>
        <h1 className="home-logo"><img src="/assets/logo/trick-or-bot.png" alt="Trick or Bot" /></h1>
        <p className="subtitle">할로윈 밤, 꼬마 펌킨이 사탕 단속 유령 부우를 피해 달빛 사탕 세 개를 모으고, 축제 종이 울리기 전에 비밀 사탕 축제로 탈출하세요!!</p>
        <div className="hero-decoration" aria-hidden="true">☾ <span>✦</span> 🎃 <span>✦</span> ☽</div>
      </section>

      <Panel title="LEVEL SELECT" className="level-panel">
        <div className="level-panel-heading">
          <p>레벨을 선택하세요</p>
          <span className="muted">LEVEL 01 — 05</span>
        </div>
        <div className="level-grid">
          {levels.map((level) => (
            <button
              key={level.id}
              type="button"
              className={`level-card ${selectedLevel === level.id ? 'selected' : ''}`}
              onClick={() => onSelectLevel(level.id)}
              aria-pressed={selectedLevel === level.id}
              disabled={available != null && !ready(level.id)}
            >
              <span className="level-no">LEVEL {String(level.id).padStart(2, '0')}</span>
              <strong>{config(level.id)?.name ?? level.name}</strong>
              <small>제한 시간 {duration(level.id)}</small>
              <span className="level-card-foot" aria-hidden="true">
                {available != null && !ready(level.id) ? '준비 중' : selectedLevel === level.id ? '● 선택됨' : '○ 선택 가능'}
              </span>
            </button>
          ))}
        </div>
        <div className="home-action-row">
          <div className="selected-level-info">
            <span className="muted">선택한 레벨</span>
            <strong>LEVEL {selectedLevel} · {config(selectedLevel)?.name ?? levels.find((level) => level.id === selectedLevel)?.name}</strong>
          </div>
          <button className="primary-button" type="button" onClick={onOpenPlayer} disabled={!ready(selectedLevel)}>
            게임 시작 →
          </button>
        </div>
        <p className="home-notice">
          {available == null ? '게임 서버 확인 중…' : available.length === 0 ? '게임 서버에 연결할 수 없습니다. 백엔드가 켜져 있는지 확인하세요.'
            : '게임은 3초 후 시작됩니다. W 전진, A 좌회전, D 우회전.'}
        </p>
      </Panel>
    </main>
  );
}
