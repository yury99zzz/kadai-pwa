import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// PWA 化（manifest と Service Worker）はステップ6で vite-plugin-pwa を足す
export default defineConfig({
  plugins: [react()],
  server: {
    // 開発中は API をバックエンドのコンテナに転がす
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/healthz': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
  build: { outDir: 'dist', emptyOutDir: true },
})
