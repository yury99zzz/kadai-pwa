import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type PortalStatus } from '../api'
import Icon from '../Icon'
import { CardTitle } from '../ui'

function full(iso: string | null): string {
  if (!iso) return 'まだありません'
  return new Date(iso).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })
}

// 運用者：大学ポータルの取り込みの状態と「今すぐ取得」
export default function PortalCard({ onError }: { onError: (m: string) => void }) {
  const [st, setSt] = useState<PortalStatus | null>(null)
  const [message, setMessage] = useState<string | null>(null)

  const load = useCallback(() => {
    api
      .adminPortal()
      .then(setSt)
      .catch((e) => onError(e instanceof Error ? e.message : '読み込めませんでした'))
  }, [onError])
  useEffect(load, [load])

  async function sync() {
    try {
      await api.adminPortalSync()
      setMessage('取得を始めました。1〜3分ほどかかります。')
      window.setTimeout(load, 5000)
    } catch (e) {
      onError(e instanceof Error ? e.message : '始められませんでした')
    }
  }

  if (!st) return null
  const s = st.summary as Record<string, number> | null
  return (
    <>
      <div className="card">
        <CardTitle icon="portal">大学ポータル（休講・補講・教室変更、お知らせ）</CardTitle>
        {!st.enabled ? (
          <p className="muted">
            無効です。サーバーの .env に PORTAL_USER_ID と PORTAL_PASSWORD を書くと、毎日 {st.sync_times.join('・')} に取り込みます。
          </p>
        ) : (
          <>
            {st.auth_invalid && (
              <div className="error">ログインできずに止まっています。.env の ID・パスワードを確かめてから「今すぐ取得」で再開してください。</div>
            )}
            <div className="row">
              <label>取得の時刻</label>
              <span>{st.sync_times.join('・')}</span>
            </div>
            <div className="row">
              <label>最後に成功</label>
              <span>{full(st.last_ok_at)}</span>
            </div>
            <div className="row">
              <label>掲示中の休講など</label>
              <span>{st.notices_active}件</span>
            </div>
            <div className="row">
              <label>お知らせ</label>
              <span>
                {st.messages_total}件（メンバーに表示 {st.messages_visible}件）
              </span>
            </div>
            {s && (
              <div className="row">
                <label>直近の取得</label>
                <span>
                  新しい掲示{s.notices_new}・お知らせ{s.messages_new}・リクエスト{s.requests}回
                </span>
              </div>
            )}
            {st.last_error && (
              <div className="row">
                <span className="muted wrap-any">
                  {full(st.last_error_at)}：{st.last_error}
                </span>
              </div>
            )}
            <div className="btn-row">
              <button className={st.running ? 'spinning' : ''} onClick={() => void sync()} disabled={st.running}>
                <Icon name="refresh" />
                {st.running ? '取得中…' : '今すぐ取得'}
              </button>
              <Link className="btn" to="/notices">
                <Icon name="notices" />
                お知らせを見る
              </Link>
            </div>
            {message && <div className="notice">{message}</div>}
          </>
        )}
      </div>
    </>
  )
}
