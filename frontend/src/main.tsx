import React from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'

import App from './App'
import ErrorBoundary from './ErrorBoundary'
import './styles.css'
import './design.css'
import { setupAutoUpdate } from './update'

// 席決めページは /seat/index.html の静的ファイル。Caddy は /seat/ をアプリの index.html で返すので、
// /seat・/seat/ で来た時はここからすぐ移す（Caddy の設定変更・再起動をしないため）
if (location.pathname === '/seat' || location.pathname === '/seat/') location.replace('/seat/index.html' + location.hash)

setupAutoUpdate()

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <BrowserRouter>
      <ErrorBoundary>
        <App />
      </ErrorBoundary>
    </BrowserRouter>
  </React.StrictMode>,
)
