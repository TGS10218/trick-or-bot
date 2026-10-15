// 레벨 선택 화면. 게임 서버에 설정이 있는 레벨(/api/levels)만 시작할 수 있다.

import React, { useEffect, useState } from "react";
import { levels } from '../data/levels.js';
import { preloadReadyCards } from '../game/readyCardData.js';

// 레벨 선택. 게임 서버에 설정이 있는 레벨만 시작할 수 있다 (GET /api/levels)
export default function HomePage({ selectedLevel, onSelectLevel, onOpenPlayer }) {
  const [available, setAvailable] = useState(null);  // 서버에 준비된 레벨 id 목록, null = 확인 중
  useEffect(() => { preloadReadyCards(selectedLevel); }, [selectedLevel]);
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
      <header className="home-heading">
        <div>
          <h1>레벨 선택</h1>
          <p>다섯 가지 밤, 플레이할 레벨을 골라주세요.</p>
        </div>
        <img className="home-logo" src="/assets/logo/trick-or-bot.png" alt="Trick or Bot" />
      </header>

      <section className="level-grid" aria-label="레벨 목록">
        {levels.map((level) => (
          <button
            key={level.id}
            type="button"
            className={`level-card ${selectedLevel === level.id ? 'selected' : ''}`}
            onClick={() => onSelectLevel(level.id)}
            aria-pressed={selectedLevel === level.id}
            aria-label={`레벨 ${level.id} ${config(level.id)?.name ?? level.name}`}
            aria-describedby={`level-description-${level.id}`}
            disabled={available != null && !ready(level.id)}
          >
            <span className="level-card-art" style={{ backgroundPositionX: `${(level.id - 1) * 25}%` }} aria-hidden="true" />
            <span className="level-card-heading">
              <span className="level-no"><b>{String(level.id).padStart(2, '0')}</b> <span>LEVEL</span></span>
              <strong className="level-name">{config(level.id)?.name ?? level.name}</strong>
            </span>
            {available != null && !ready(level.id)
              ? <span className="level-card-state">준비 중</span>
              : selectedLevel === level.id && <span className="level-card-check" aria-hidden="true">✓</span>}
            <span className="level-card-bottom">
              <span className="level-description" id={`level-description-${level.id}`}>
                <span>{level.description}</span>
                <span>{level.tip}</span>
              </span>
              <span className="level-features">{level.features}</span>
            </span>
          </button>
        ))}
      </section>

      <div className="home-actions">
        <div className="home-selection" aria-live="polite">
          <span className="home-selection-mark" aria-hidden="true">✓</span>
          <div>
            <small>선택한 레벨</small>
            <strong><span>LEVEL {String(selectedLevel).padStart(2, '0')}</span> {config(selectedLevel)?.name ?? levels.find((level) => level.id === selectedLevel)?.name}</strong>
          </div>
        </div>
        <div className="home-start-row">
          <span className="home-duration">제한 시간 <b>{duration(selectedLevel)}</b></span>
          <button className="home-start" type="button" onClick={onOpenPlayer} disabled={!ready(selectedLevel)}>
            이 레벨 시작 <span aria-hidden="true">→</span>
          </button>
        </div>
      </div>

      <footer className="home-footer">
        <div className="home-controls" aria-label="조작 안내">
          <span><kbd>W</kbd> 전진</span><span><kbd>A</kbd> 좌회전</span><span><kbd>D</kbd> 우회전</span>
        </div>
        <p className="home-notice" role="status">
          {available == null ? '게임 서버 확인 중…' : available.length === 0 ? '게임 서버에 연결할 수 없습니다. 백엔드가 켜져 있는지 확인하세요.'
            : '게임은 시작 버튼을 누르면 3초 후 시작됩니다.'}
        </p>
      </footer>
    </main>
  );
}
