import { Link } from 'react-router-dom'

import type { Me } from '../api'

// 席決めページ（/seat/）はアプリとは別の静的ページ。アプリから開いた時だけ「課題アプリに戻る」を出すための目印
export const SEAT_FROM_APP_KEY = 'seat:from-app'

export default function MenuPage({ me }: { me: Me }) {
  return (
    <>
      <header className="top">
        <h1>メニュー</h1>
      </header>

      <div className="card menu">
        <Link to="/notices" className="menu-row">
          <span>大学からのお知らせ</span>
          <small className="muted">ポータルに届いたお知らせ（添付ファイルも見られます）</small>
        </Link>
        <Link to="/settings" className="menu-row">
          <span>設定</span>
          <small className="muted">表示名・通知・Canvas 連携</small>
        </Link>
        <Link to="/patch-notes" className="menu-row">
          <span>パッチノート</span>
          <small className="muted">アプリの更新内容</small>
        </Link>
        {me.is_admin && (
          <Link to="/admin" className="menu-row">
            <span>管理</span>
            <small className="muted">運用者だけ</small>
          </Link>
        )}
      </div>

      <p className="muted menu-label">遊び</p>
      <div className="card menu">
        <a
          href="/seat/index.html"
          className="menu-row"
          onClick={() => {
            try {
              sessionStorage.setItem(SEAT_FROM_APP_KEY, '1')
            } catch {
              // 保存できなくても開ける（戻るリンクが出ないだけ）
            }
          }}
        >
          <span>せーので席決め</span>
          <small className="muted">飲み会などの席を、みんなで「せーの」で決める。ログインなしで誰でも参加できる</small>
        </a>
      </div>
    </>
  )
}
