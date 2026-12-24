import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { api, type CanvasLink, type Me } from '../api'
import Icon, { type IconName } from '../Icon'
import { recall, remember } from '../cache'
import { noticeLead } from '../NextNotices'
import { usePending } from '../useAhead'
import { useClock } from '../useClock'
import { PageHeader } from '../ui'

// 席決めページ（/seat/）はアプリとは別の静的ページ。アプリから開いた時だけ「課題アプリに戻る」を出すための目印
export const SEAT_FROM_APP_KEY = 'seat:from-app'

// メニューの行：アイコン＋名前と説明＋右端の山形
function RowBody({ icon, title, desc }: { icon: IconName; title: string; desc: ReactNode }) {
  return (
    <>
      <Icon name={icon} size={20} />
      <span className="menu-text">
        <b data-title>{title}</b>
        <small>{desc}</small>
      </span>
      <Icon name="chevronRight" className="chev" />
    </>
  )
}

function canvasDesc(link: CanvasLink | null): ReactNode {
  if (link === null || !link.available) return '提出済みの自動判定・アプリからの提出'
  if (link.admin_token) return '運用者のトークンで取得中'
  if (link.status === 'invalid') return <span className="menu-alert">連携が切れています。つなぎ直してください</span>
  return link.linked ? '連携中' : '未連携（つなぐと、提出済みが自動で付きます）'
}

// 小テストの設定の今の状態。自動提出は提出を取り消せないので、オンかオフかを必ず先に見せる
function quizDesc(me: Me): string {
  const auto = `自動提出：${me.quiz_auto_submit ? 'オン' : 'オフ'}`
  if (!me.quiz_share_available) return auto
  return `${auto}・自分の回答：${me.quiz_share_answers ? '見せる' : '見せない'}`
}

export default function MenuPage({ me }: { me: Me }) {
  const pending = usePending()
  useClock()
  const [link, setLink] = useState<CanvasLink | null>(() => recall('canvas-link'))
  useEffect(() => {
    api
      .canvasLink()
      .then((l) => {
        remember('canvas-link', l)
        setLink(l)
      })
      .catch(() => undefined)
  }, [])

  return (
    <>
      <PageHeader title="メニュー" lead={pending ? noticeLead(pending, me) : undefined} />

      <div className="card menu">
        <Link to="/notices" className="menu-row">
          <RowBody icon="notices" title="大学からのお知らせ" desc="ポータルに届いたお知らせ（添付ファイルも見られます）" />
        </Link>
      </div>

      <h2 className="section">設定</h2>
      <div className="card menu">
        <Link to="/settings/notify" className="menu-row">
          <RowBody
            icon="bell"
            title="通知"
            desc={me.push_count > 0 ? `オン（${me.push_count}台）` : <span className="menu-alert">オフ：締切のお知らせが届きません</span>}
          />
        </Link>
        <Link to="/settings/canvas" className="menu-row">
          <RowBody icon="link" title="Canvas連携" desc={canvasDesc(link)} />
        </Link>
        <Link to="/settings/quiz" className="menu-row">
          <RowBody icon="quiz" title="小テスト" desc={quizDesc(me)} />
        </Link>
        <Link to="/settings/account" className="menu-row">
          <RowBody icon="user" title="アカウント" desc={`${me.display_name}・ログインしている端末`} />
        </Link>
      </div>

      <h2 className="section">このアプリについて</h2>
      <div className="card menu">
        <Link to="/patch-notes" className="menu-row" data-testid="patch-notes-link">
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

      <p className="muted center app-version" id="app-version">
        アプリの版：{__BUILD_TIME__}
      </p>
    </>
  )
}
