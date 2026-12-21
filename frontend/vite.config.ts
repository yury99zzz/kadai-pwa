import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

// 画面の版（ビルドした日時、日本時間）。設定画面に出し、古い版のままか分かるようにする
const BUILD_TIME = new Date().toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo', hour12: false })

export default defineConfig({
  define: { __BUILD_TIME__: JSON.stringify(BUILD_TIME) },
  plugins: [
    react(),
    VitePWA({
      // プッシュ通知を自分で書くので、Service Worker は src/sw.ts を使う
      strategies: 'injectManifest',
      srcDir: 'src',
      filename: 'sw.ts',
      registerType: 'autoUpdate',
      injectRegister: 'auto',
      includeAssets: ['apple-touch-icon.png', 'favicon.png'],
      manifest: {
        name: '課題リマインダー',
        short_name: '課題',
        description: '未提出の課題だけを締切前に知らせます',
        lang: 'ja',
        start_url: '/',
        scope: '/',
        display: 'standalone',
        background_color: '#f6f7f9',
        theme_color: '#1f6feb',
        icons: [
          { src: '/pwa-192x192.png', sizes: '192x192', type: 'image/png' },
          { src: '/pwa-512x512.png', sizes: '512x512', type: 'image/png' },
          {
            src: '/maskable-512x512.png',
            sizes: '512x512',
            type: 'image/png',
            purpose: 'maskable',
          },
        ],
      },
      injectManifest: {
        // API は絶対にキャッシュしない
        globPatterns: ['**/*.{js,css,html,png,svg,woff2}'],
        // PDF を描くライブラリは大きいので、最初の読み込みで先にキャッシュしない（開いた時に読む）
        // 席決めページ（/seat/）はアプリとは別。古い版が残らないよう常にネットから読む
        globIgnores: ['**/pdfjs-*.js', '**/pdf.worker*.js', 'seat/**'],
      },
      devOptions: { enabled: false },
    }),
  ],
  server: {
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/healthz': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    rollupOptions: {
      output: {
        manualChunks(id) {
          // 共通の小さな部品（commonjs の変換）が pdfjs のファイルに入ると、アプリ本体が起動のたびに
          // PDF のライブラリを読むことになり、圏外では真っ白になる。必ず別のファイルに分ける
          if (id.includes('commonjsHelpers')) return 'shared'
          if (id.includes('node_modules/pdfjs-dist')) return 'pdfjs'
        },
      },
    },
  },
})
