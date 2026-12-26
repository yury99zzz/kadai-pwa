import { useState } from 'react'

import { api, type Me } from './../api'
import { startSetup } from './../SetupCard'

/** ホーム画面に追加していない iPhone の Safari かどうか。 */
function needsHomeScreen(): boolean {
  const ua = navigator.userAgent
  const isIOS = /iPad|iPhone|iPod/.test(ua)
  // ホーム画面から開いた時だけ standalone になる
  const standalone =
    (navigator as unknown as { standalone?: boolean }).standalone === true ||
    window.matchMedia('(display-mode: standalone)').matches
  return isIOS && !standalone
}

function isInAppBrowser(): boolean {
  return /Line\//i.test(navigator.userAgent)
}

export default function RegisterPage({ onRegistered }: { onRegistered: (me: Me) => void }) {
  const [mode, setMode] = useState<'register' | 'device'>('register')
  const [inviteCode, setInviteCode] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [deviceCode, setDeviceCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const me =
        mode === 'register'
          ? await api.register(inviteCode, displayName)
          : await api.deviceLogin(deviceCode)
      if (mode === 'register') startSetup()
      onRegistered(me)
    } catch (e) {
      setError(e instanceof Error ? e.message : '登録できませんでした')
    } finally {
      setBusy(false)
    }
  }

  if (isInAppBrowser()) {
    return (
      <>
        <header className="top">
          <h1>課題リマインダー</h1>
        </header>
        <div className="card">
          <p>LINE のブラウザでは通知を登録できません。</p>
          <p className="muted">
            右下のメニューから「Safari で開く」（Android は Chrome）を選んでから、もう一度この
            ページを開いてください。
          </p>
        </div>
      </>
    )
  }

  if (needsHomeScreen()) {
    return (
      <>
        <header className="top">
          <h1>課題リマインダー</h1>
        </header>
        <div className="card">
          <p>
            <strong>先にホーム画面に追加してください。</strong>
          </p>
          <p className="muted">
            iPhone では、ホーム画面に追加したアプリからでないと通知を受け取れません。登録も
            ホーム画面のアイコンから行ってください。
          </p>
          <ol className="steps">
            <li>画面下の「共有」ボタン（□に↑）を押す</li>
            <li>「ホーム画面に追加」を選ぶ</li>
            <li>「追加」を押す</li>
            <li>ホーム画面にできたアイコンから開く</li>
          </ol>
          <p className="muted">追加したら、招待コードを入力して登録します。</p>
        </div>
      </>
    )
  }

  return (
    <>
      <header className="top">
        <h1>課題リマインダー</h1>
      </header>

      <div className="tabs" role="tablist">
        <button type="button" role="tab" aria-selected={mode === 'register'} onClick={() => setMode('register')}>
          はじめて使う
        </button>
        <button type="button" role="tab" aria-selected={mode === 'device'} onClick={() => setMode('device')}>
          端末を追加する
        </button>
      </div>

      <form className="card" onSubmit={submit}>
        {mode === 'register' ? (
          <>
            <label className="field">
              <span>招待コード（6文字）</span>
              <input
                type="text"
                value={inviteCode}
                onChange={(e) => setInviteCode(e.target.value)}
                autoCapitalize="characters"
                autoComplete="off"
                placeholder="ABC123"
                required
              />
            </label>
            <label className="field">
              <span>表示名</span>
              <input
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="たろう"
                maxLength={32}
                required
              />
            </label>
          </>
        ) : (
          <label className="field">
            <span>
              ワンタイムコード（使えている端末の「メニュー → アカウント」で発行。ログインが外れた時は、運用者に発行してもらう）
            </span>
            <input
              type="text"
              value={deviceCode}
              onChange={(e) => setDeviceCode(e.target.value)}
              autoCapitalize="characters"
              autoComplete="off"
              required
            />
          </label>
        )}

        {error && <div className="error">{error}</div>}

        <button className="primary" type="submit" disabled={busy} style={{ width: '100%' }}>
          {busy ? '処理中…' : mode === 'register' ? '登録する' : 'ログインする'}
        </button>
      </form>

      <div className="card privacy">
        <p className="muted">
          登録で保存するのは、<strong>表示名</strong>、<strong>受講しているコース</strong>、
          <strong>提出済み・ミュートの記録</strong>、<strong>カレンダーの予定</strong>、
          <strong>通知の送り先</strong>です。大学の ID やパスワードは預かりません。
        </p>
        <details>
          <summary>ほかの人に見えるもの</summary>
          <ul className="muted">
            <li>表示名は、カレンダーの予定に人を加える時に、ほかのメンバーにも見えます。</li>
            <li>課題の提出状況は、ほかのメンバーには見えません。運用者は、管理のために確認できます。</li>
            <li>
              Canvas と連携して使います。連携すると、小テストの回答と得点も保存します。「みんなの回答」が使える時は、
              同じコースの連携した人に表示名つきで見えます。連携のあとに自分の分を出さない設定にもできます。
            </li>
          </ul>
        </details>
      </div>
    </>
  )
}
