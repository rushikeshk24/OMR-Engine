import path from 'node:path';
import type { IncomingMessage } from 'node:http';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const backendTarget = process.env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000';

const spaProxy = {
  target: backendTarget,
  changeOrigin: true,
  bypass(req: IncomingMessage) {
    if (req.headers.accept?.includes('text/html')) {
      return '/index.html';
    }
    return undefined;
  },
};

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/auth': spaProxy,
      '/sources': spaProxy,
      '/decisions': spaProxy,
      '/ask': spaProxy,
      '/graph': spaProxy,
      '/impact': spaProxy,
      '/agents': spaProxy,
      '/review-queue': spaProxy,
      '/feedback': spaProxy,
    },
  },
});
