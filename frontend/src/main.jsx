// 앱 시작점. 개발 모드의 ?artPreview 는 아트 미리보기(ArtPreview), 그 외에는 App 을 #root 에 그린다.

import React, { lazy, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import './styles.css';

// Development-only, disconnected art inspection. It never starts GameEngine.
const params = new URLSearchParams(location.search);
const preview = import.meta.env.DEV && (params.has('artPreview') || params.has('demo'));
const ArtPreview = import.meta.env.DEV ? lazy(() => import('./game/ArtPreview.jsx')) : null;

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    {preview ? <Suspense fallback={<p>아트 미리보기 불러오는 중…</p>}><ArtPreview /></Suspense> : <App />}
  </React.StrictMode>
);
