import { SLIDE_STATE_KEY } from '../slideState'
import { PDF_POSITION_KEY, parsePdfPositions } from '../pdfPosition'
import { removeBook } from '../books'
import { useCallback, useEffect, useState } from 'react'

import { api, type DeviceSession, type Me } from './../api'
import { formatFull } from './../time'
import { clearCache } from '../cache'
import Icon from '../Icon'
import { CardTitle, LoadError, PageHeader } from '../ui'
import { useSaver } from './settingsShared'

// 設定「アカウント」。表示名・ログインしている端末・登録の削除
export default function AccountSettingsPage({ me, onChange }: { me: Me; onChange: (me: Me) => void }) {
  const { busy, run, patch, toast } = useSaver(onChange)
  const [name, setName] = useState(me.display_name)
  const [deviceCode, setDeviceCode] = useState<string | null>(null)
  const [sessions, setSessions] = useState<DeviceSession[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoadError(null)
    try {
      setSessions(await api.sessions())
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : '端末の一覧を読み込めませんでした')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function leaveDevice() {
    try {
      if (me.library_key) {
        await removeBook(me.library_key)
        localStorage.removeItem(SLIDE_STATE_KEY + '.' + me.library_key)
        for (const key of Object.keys(localStorage)) {
          if (key.startsWith('book.' + me.library_key + '.') && key.endsWith('.anchors')) localStorage.removeItem(key)
        }
        const positions = parsePdfPositions(localStorage.getItem(PDF_POSITION_KEY))
        for (const k of Object.keys(positions)) if (k.startsWith('book.' + me.library_key + '.')) delete positions[k]
        localStorage.setItem(PDF_POSITION_KEY, JSON.stringify(positions))
      }
    } catch {
      alert('端末の保存データを消去できませんでした。ブラウザのサイトデータを消去してください。')
    }
    try { localStorage.removeItem('kadai.cache.me') } catch {}
    await clearCache()
    window.location.assign('/')
  }

  async function logout(s: DeviceSession) {
    const text = s.is_current
      ? 'この端末の教科書を消去してログアウトします。もう一度使うには、ほかの端末か運用者に発行してもらうコードが必要です。よろしいですか？'
      : `「${s.device}」をログアウトさせます。その端末への通知も止まります。よろしいですか？`
    if (!window.confirm(text)) return
    const ok = await run(
      async () => {
        await api.deleteSession(s.id)
        if (s.is_current) await leaveDevice()
        else await load()
      },
      s.is_current ? null : 'ログアウトさせました。',
      'ログアウトできませんでした',
    )
    if (ok && !s.is_current) onChange(await api.me().catch(() => me))
  }

  async function removeMe() {
    if (!window.confirm('この端末の教科書と登録・通知設定をすべて削除します。よろしいですか？')) return
    await run(
      async () => {
        await api.deleteMe()
        await leaveDevice()
      },
      null,
      '削除できませんでした',
    )
  }

  return (
    <>
      <PageHeader title="アカウント" back={{ to: '/menu', label: 'メニュー' }} />
      {toast}

      <div className="card">
        <CardTitle>表示名</CardTitle>
        <label className="field">
          <input type="text" aria-label="表示名" value={name} maxLength={32} onChange={(e) => setName(e.target.value)} />
        </label>
        <button
          disabled={busy || name.trim() === '' || name.trim() === me.display_name}
          onClick={() => void patch({ display_name: name.trim() })}
        >
          表示名を保存
        </button>
      </div>

      <div className="card" id="devices">
        <CardTitle>ログインしている端末</CardTitle>
        <p className="muted">失くした端末や使わなくなった端末は、ここからログアウトさせられます。</p>
        {loadError && <LoadError message={loadError} onRetry={() => void load()} />}
        {sessions?.map((s) => (
          <div className="device-row" key={s.id}>
            <span>
              <b>{s.device}</b>
              {s.is_current && <span className="badge ok">この端末</span>}
              <small className="muted">最後に使った日時：{formatFull(s.last_seen_at ?? s.created_at)}</small>
            </span>
            <button className="small" disabled={busy} aria-label={`${s.device}をログアウト`} onClick={() => void logout(s)}>
              ログアウト
            </button>
          </div>
        ))}
      </div>

      <div className="card">
        <CardTitle>別の端末でも使う</CardTitle>
        <button
          disabled={busy}
          onClick={() =>
            void run(async () => setDeviceCode((await api.createDeviceCode()).code), null, 'コードを発行できませんでした')
          }
        >
          端末を追加するコードを発行
        </button>
        {deviceCode && (
          <div className="center">
            <p className="code">{deviceCode}</p>
            <p className="muted">10分だけ使えます。別の端末で開いて「端末を追加する」に入力してください。</p>
          </div>
        )}
      </div>

      <div className="card">
        <CardTitle>登録の削除</CardTitle>
        <p className="muted">
          自分のデータ（表示名、受講しているコース、提出済み・ミュート、小テストの回答、通知の送り先、Canvas連携のトークン）をすべて消します。
        </p>
        <button className="danger" disabled={busy} onClick={() => void removeMe()}>
          <Icon name="trash" />
          登録を削除する
        </button>
      </div>
    </>
  )
}
