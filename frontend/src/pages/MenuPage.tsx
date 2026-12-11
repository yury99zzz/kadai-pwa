import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import type { Me } from '../api'
import Icon, { type IconName } from '../Icon'
import { PageHeader } from '../ui'

// 席決めページ（/seat/）はアプリとは別の静的ページ。アプリから開いた時だけ「課題アプリに戻る」を出すための目印
export const SEAT_FROM_APP_KEY = 'seat:from-app'

// メニューの行：アイコン＋名前と説明＋右端の山形
function RowBody({ icon, title, desc }: { icon: IconName; title: string; desc: ReactNode }) {
  return (
    <>
      <Icon name={icon} size={20} />
      <span className="menu-text">
        <b>{title}</b>
        <small>{desc}</small>
      </span>
      <Icon name="chevronRight" className="chev" />
    </>
  )
}

export default function MenuPage({ me }: { me: Me }) {
  return (
    <>
      <PageHeader title="メニュー" />

      <div className="card menu">
        <Link to="/notices" className="menu-row">
          <RowBody icon="notices" title="大学からのお知らせ" desc="ポータルに届いたお知らせ（添付ファイルも見られます）" />
        </Link>
        <Link to="/settings" className="menu-row">
          <RowBody icon="settings" title="設定" desc="表示名・通知・Canvas 連携" />
        </Link>
        <Link to="/patch-notes" className="menu-row">
          <RowBody icon="history" title="パッチノート" desc="アプリの更新内容" />
        </Link>
        {me.is_admin && (
          <Link to="/admin" className="menu-row">
            <RowBody icon="admin" title="管理" desc="運用者だけ" />
          </Link>
        )}
      </div>

      <h2 className="section">遊び</h2>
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
          <RowBody
            icon="seat"
            title="せーので席決め"
            desc="飲み会などの席を、みんなで「せーの」で決める。ログインなしで誰でも参加できる"
          />
        </a>
      </div>
    </>
  )
}
