// 최상위 화면 전환(인트로 → 인트로 영상 → 타이틀 → 레벨 선택 → 플레이 → 순위, 관리자)과
// 관리자 로그인 상태·상단바·로비 배경음을 관리한다.

import "./title.css";
import React, { useEffect, useRef } from "react";
import { useState } from 'react';
import HomePage from './pages/HomePage.jsx';
import GameMenus from './components/GameMenus.jsx';
import PlayerPage from './pages/PlayerPage.jsx';
import AdminPage from './pages/AdminPage.jsx';
import LeaderboardPage from './pages/LeaderboardPage.jsx';
import ComparePage from './pages/ComparePage.jsx';
import ReplayPage from './pages/ReplayPage.jsx';
import { playBgm, playClick, stopBgm, unlockAudio } from './game/audio.js';
import introVideo from '../assets/source/intro.mp4';

// 관리자 상단바 메뉴 (로그인한 동안 게임 화면 위에 고정)
const ADMIN_MENU = [
  { id: 'home', label: '메인 / 레벨 선택' },
  { id: 'player', label: '플레이어 화면' },
  { id: 'admin', label: '로봇 제어' },
];
const ADMIN_PAGES = new Set(['home', 'player', 'admin', 'leaderboard', 'replay', 'compare']);

export default function App() {
  const [page, setPage] = useState('intro');
  const [selectedLevel, setSelectedLevel] = useState(1);
  const [adminToken, setAdminToken] = useState(null);  // 게임 서버가 준 관리자 토큰 (새로고침하면 다시 로그인)
  const [adminConn, setAdminConn] = useState(null);    // 로봇 제어 화면의 /ws/admin 연결 상태 (상단바 표시)
  const [lastRecord, setLastRecord] = useState(null);  // 클리어 후 저장한 기록 {lv, id}
  const [replayTarget, setReplayTarget] = useState(null);  // 리더보드에서 고른 리플레이 {id, lv, nickname, time}
  const [compareTarget, setCompareTarget] = useState(null);  // 리더보드에서 고른 비교 대상 {a, b} (각각 위와 같은 모양)

  useEffect(() => {
    if (page !== 'intro') return;

    const timer = setTimeout(() => {
      setPage('video');
    }, 3500);

    return () => clearTimeout(timer);
  }, [page]);

  // 인트로 영상: 끝나거나 Enter·ESC를 누르면 바로 타이틀로 넘어간다
  const introVideoRef = useRef(null);
  useEffect(() => {
    if (page !== 'video') return;

    const video = introVideoRef.current;
    // 소리 있는 자동재생이 막히면(사용자 입력 전) 음소거로라도 재생한다
    video?.play().catch(() => {
      video.muted = true;
      video.play().catch(() => setPage('title'));
    });

    const onKey = (e) => {
      if (e.key === 'Enter' || e.key === 'Escape') {
        e.preventDefault();
        setPage('title');
      }
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [page]);

  // 배경음: 타이틀·레벨 선택은 로비 곡, 관리자 화면은 끈다 (게임 화면 곡은 PlayerPage가 정한다)
  useEffect(() => {
    if (page === 'title' || page === 'home') playBgm('lobby');
    if (page === 'admin') stopBgm();
  }, [page]);

  // 소리는 사용자 입력 뒤에만 난다. 버튼을 누르면 "뽁"
  useEffect(() => {
    const onDown = (e) => {
      unlockAudio();
      if (e.target.closest('button')) playClick();
    };
    addEventListener('pointerdown', onDown);
    return () => removeEventListener('pointerdown', onDown);
  }, []);

  // 다른 화면이 플레이 중이면 레벨 선택을 건너뛰고 진행 중인 레벨의 관전 화면으로 간다
  // (관전 여부는 게임 서버가 /ws/game에서 정한다. 여기서는 레벨만 맞춘다)
  const openGame = async (fallback) => {
    const st = await fetch('/api/game').then((r) => (r.ok ? r.json() : null)).catch(() => null);
    if (st?.watch) { setSelectedLevel(st.lv); setPage('player'); } else fallback();
  };

  const logout = async () => {
    const token = adminToken;
    setAdminToken(null);
    setPage('title');
    if (token) {
      await fetch('/api/admin/logout', { method: 'POST', headers: { Authorization: `Bearer ${token}` } }).catch(() => {});
    }
  };

  return (
    <div className="app-shell">
      {adminToken && ADMIN_PAGES.has(page) && (
        <header className="admin-topbar rc-topbar">
          <div className="rc-topbar-brand">TRICK OR BOT <small>관리자</small></div>

          <nav>
            {ADMIN_MENU.map((m) => (
              <button key={m.id} className={page === m.id ? 'active' : ''} onClick={() => setPage(m.id)}>
                {m.label}
              </button>
            ))}
          </nav>
          <div className="rc-topbar-right">
            {page === 'admin' && adminConn && (
              <span className={`rc-conn rc-conn-${adminConn}`}>
                <i />{adminConn === 'open' ? '게임 서버 연결' : adminConn === 'connecting' ? '연결 중…' : '연결 끊김'}
              </span>
            )}
            <button className="rc-logout" onClick={logout}>로그아웃</button>
          </div>
        </header>
      )}


      {page === 'intro' && (
        <div className="intro-screen">
          <h1 className="intro-logo">
            <img src="/assets/logo/trick-or-bot.png" alt="Trick or Bot" />
          </h1>
        </div>
      )}

      {page === 'video' && (
        <div className="intro-video-screen">
          <video
            ref={introVideoRef}
            src={introVideo}
            playsInline
            onEnded={() => setPage('title')}
            onError={() => setPage('title')}
          />
          <p className="intro-video-skip">Enter / ESC 건너뛰기</p>
        </div>
      )}

      {page === 'title' && (
        <main className="title-screen">
            <GameMenus onAdminLogin={(token) => { setAdminToken(token); setPage('admin'); }} />
          <div className="title-content">
            <div className="title-pumpkin">🎃</div>
            <h1 className="game-title game-title-logo">
              <img src="/assets/logo/trick-or-bot.png" alt="Trick or Bot" />
              <span className="game-title-sub">Candy Escape</span>
            </h1> 
            <button
              className="game-start-button"
              onClick={() => openGame(() => setPage('home'))}
            >
              ▶ GAME START
            </button>
          </div>
        </main>
      )}
      {page === 'home' && <HomePage selectedLevel={selectedLevel} onSelectLevel={setSelectedLevel} onOpenPlayer={() => openGame(() => setPage('player'))} />}
      {page === 'player' && (
        <PlayerPage
          selectedLevel={selectedLevel}
          onRestart={() => setPage('home')}
          onLeaderboard={(record) => { setLastRecord(record); setPage('leaderboard'); }}
        />
      )}
      {page === 'leaderboard' && (
        <LeaderboardPage lv={lastRecord?.lv ?? selectedLevel} highlightId={lastRecord?.id} onHome={() => setPage('home')}
          onReplay={(target) => { setReplayTarget(target); setPage('replay'); }}
          onCompare={(a, b) => { setCompareTarget({ a, b }); setPage('compare'); }} />
      )}
      {page === 'replay' && replayTarget && (
        <ReplayPage target={replayTarget} onBack={() => setPage('leaderboard')} />
      )}
      {page === 'compare' && compareTarget && (
        <ComparePage a={compareTarget.a} b={compareTarget.b} onBack={() => setPage('leaderboard')} />
      )}
      {page === 'admin' && (adminToken
        ? <AdminPage token={adminToken} onRelogin={logout} onConnChange={setAdminConn} />
        : <main className="page rc-relogin"><p>관리자 로그인이 필요합니다.</p><button className="primary-button" onClick={() => setPage('title')}>로그인 화면으로</button></main>)}
    </div>
  );
}
