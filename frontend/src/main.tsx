import React from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'

import App from './App'
import './styles.css'
import { setupAutoUpdate } from './update'

// 席決めページは /seat/ の静的ファイル。末尾の / なしで来た時はアプリではなくそちらへ
if (location.pathname === '/seat') location.replace('/seat/' + location.hash)

setupAutoUpdate()

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </React.StrictMode>,
)
