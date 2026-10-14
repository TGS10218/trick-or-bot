// Vite 설정. 개발 서버(5173)에서 /api·/ws 를 게임 서버(8000)로 넘기고,
// 오프라인 아트 미리보기 JSON(.art-preview/session.json)을 개발 중에만 제공한다.

import { readFile } from 'node:fs/promises';

// Generated art fixtures are served only in development, never copied to dist.
const artPreviewSnapshot = {
  name: 'offline-art-snapshot',
  configureServer(server) {
    server.middlewares.use('/art-preview/session.json', async (request, response, next) => {
      if (request.method !== 'GET') return next();
      try {
        const data = await readFile(new URL('./.art-preview/session.json', import.meta.url));
        response.setHeader('Content-Type', 'application/json; charset=utf-8');
        response.setHeader('Cache-Control', 'no-store');
        response.end(data);
      } catch {
        response.statusCode = 404;
        response.end('Run npm run art:prepare first.');
      }
    });
  },
};

// 개발 서버(5173)에서 게임 서버(FastAPI, 8000)로 API·WebSocket을 넘긴다
export default {
  plugins: [artPreviewSnapshot],
  server: {
    proxy: {
      '/api': 'http://localhost:8000',
      '/ws': { target: 'ws://localhost:8000', ws: true },
    },
  },
};
