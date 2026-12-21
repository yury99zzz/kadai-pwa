import { useCallback, useEffect, useRef, useState } from 'react'

import { api, type CanvasLink } from './../api'
import { formatFull } from './../time'
import { expiryNote, lastExtendedText } from './../tokenExtend'
import { CardTitle } from '../ui'

// 設定「Canvas連携」の本体。預かるのはアクセストークンだけで、画面にもAPIにも二度と出さない。
export default function CanvasLinkCard() {
  const [link, setLink] = useState<CanvasLink | null>(null)
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const poll = useRef<number | null>(null)

  const stopPolling = useCallback(() => {
    if (poll.current !== null) {
      window.clearInterval(poll.current)
      poll.current = null
    }
  }, [])

  // 連携直後は初回取得が裏で走るので、終わるまで数秒ごとに状態を見る
  const startPolling = useCallback(() => {
    stopPolling()
    let tries = 0
    poll.current = window.setInterval(() => {
      tries += 1
      void api.canvasLink().then((l) => {
        setLink(l)
        if (l.initial_synced || tries >= 40) {
          stopPolling()
          if (l.initial_synced) {
            setNotice(
              '連携しました。Canvasで提出した課題は自動で「提出済み」になります。今のQの受講コースにもチェックを入れました。',
            )
          }
        }
      })
    }, 3000)
  }, [stopPolling])

  useEffect(() => {
    api
      .canvasLink()
      .then((l) => {
        setLink(l)
        if (l.linked && l.status === 'ok' && !l.initial_synced) startPolling()
      })
      .catch(() => setLink(null))
    return stopPolling
  }, [startPolling, stopPolling])

  async function connect() {
    setError(null)
    setNotice(null)
    setBusy(true)
    try {
      setLink(await api.putCanvasLink(token))
      setToken('')
      startPolling()
    } catch (e) {
      setError(e instanceof Error ? e.message : '連携できませんでした')
    } finally {
      setBusy(false)
    }
  }

  async function toggleAutoExtend(on: boolean) {
    setError(null)
    setBusy(true)
    try {
      setLink(await api.setCanvasAutoExtend(on))
    } catch (e) {
      setError(e instanceof Error ? e.message : '切り替えられませんでした')
    } finally {
      setBusy(false)
    }
  }

  async function disconnect() {
    if (!window.confirm('Canvasとの連携を解除します。預かっているトークンはすぐに削除されます。')) return
    setError(null)
    setBusy(true)
    try {
      await api.deleteCanvasLink()
      stopPolling()
      setLink(await api.canvasLink())
      setNotice(
        '連携を解除し、トークンを削除しました。念のため、Canvasの設定ページでもこのトークンを削除してください。',
      )
    } catch (e) {
      setError(e instanceof Error ? e.message : '解除できませんでした')
    } finally {
      setBusy(false)
    }
  }

  // 連携機能が使えない（サーバーに鍵がない）時は欄ごと出さない
  if (link === null || !link.available) return null

  const syncing = link.linked && link.status === 'ok' && !link.initial_synced
  const showForm = !link.linked || link.status === 'invalid'
  const note = expiryNote(link)
  const lastExtended = lastExtendedText(link)

  return (
    <div className="card" id="canvas-link">
      <CardTitle icon="link">Canvasと連携（任意）</CardTitle>

      {error && <div className="error">{error}</div>}
      {notice && <div className="notice">{notice}</div>}

      {link.linked && link.status === 'ok' && (
        <>
          <p style={{ marginTop: 0 }}>
            <span className="badge ok">連携中</span>
            {syncing ? (
              <span className="muted"> Canvasから取得中…（数十秒かかることがあります）</span>
            ) : (
              <span className="muted"> 最終取得：{formatFull(link.last_sync_at)}</span>
            )}
          </p>
          {note && (
            <p className={note.tone} style={{ marginTop: 0 }} data-testid="expiry-note">
              {note.text}
            </p>
          )}
          <div className="row" style={{ marginTop: 0 }}>
            <input
              id="auto-extend"
              type="checkbox"
              checked={link.auto_extend}
              disabled={busy}
              onChange={(e) => void toggleAutoExtend(e.target.checked)}
            />
            <label htmlFor="auto-extend">期限を自動で延ばす</label>
          </div>
          <p className="muted" style={{ marginTop: 0 }}>
            期限が近づくと、このアプリがトークンの期限を自動で延ばします（学校が決めた30日の上限の範囲内）。
            トークンの文字列は変わりません。{lastExtended && <span data-testid="last-extended"> {lastExtended}</span>}
          </p>
          <p className="muted">
            Canvasで提出した課題は自動で「提出済み」になり、リマインドが止まります。
            あなたが受講していて運用者が受講していないコースも、1分ごとに取得されます。
          </p>
          <div className="btn-row" style={{ marginBottom: 0 }}>
            <button className="danger" disabled={busy} onClick={() => void disconnect()}>
              連携を解除する
            </button>
          </div>
        </>
      )}

      {link.status === 'invalid' && (
        <div className="error">
          Canvasとの連携が切れています（トークンの期限切れか、Canvas側で削除された可能性があります）。
          もう一度トークンを発行して貼り付けてください。
        </div>
      )}

      {showForm && link.admin_token && (
        <p className="notice" style={{ marginTop: 0 }}>
          運用者は .env のCanvasトークンで、提出済みの自動判定やアプリからの提出ができます。連携は不要です。
        </p>
      )}

      {showForm && !link.admin_token && (
        <>
          <p style={{ marginTop: 0 }}>
            連携すると、Canvasで提出した課題が自動で「提出済み」になります。
          </p>
          <ul className="muted" style={{ paddingLeft: 20 }}>
            <li>預かるのはCanvasの「アクセストークン」だけです。大学のIDやパスワードは使いません。</li>
            <li>
              使うのは、課題と提出状況・採点やコメントの取得、授業資料の取り出し、あなたがこのアプリから行う提出（予約提出を含む）です。
            </li>
            <li>
              小テストの自分の回答と得点も保存します。「みんなの回答」が使える時は、同じコースの連携した人に
              表示名つきで見えます（連携したあと、この画面でオフにできます）。
            </li>
            <li>
              運用者は管理画面で、連携した人のCanvas上の名前・学籍番号・ログインID・メールアドレスを確認できます。
            </li>
            <li>トークンは暗号化して保存し、トークン自体は運用者の画面にも表示しません。</li>
            <li>いつでもこの画面から解除でき、解除するとすぐに削除されます。</li>
          </ul>

          <div className="btn-row">
            <button
              onClick={() => {
                if (link.token_page_url) window.open(link.token_page_url, '_blank', 'noopener')
              }}
            >
              Canvasでトークンを発行する
            </button>
            <button
              onClick={() => {
                if (!link.token_page_url) return
                // アプリからはプライベートタブで開けないので、アドレスをコピーして自分で貼ってもらう
                navigator.clipboard
                  .writeText(link.token_page_url)
                  .then(() => setNotice('Canvasのアドレスをコピーしました。プライベートタブに貼り付けて開いてください。'))
                  .catch(() => setError('コピーできませんでした: ' + link.token_page_url))
              }}
            >
              アドレスをコピー
            </button>
          </div>
          <ol className="steps">
            <li>開いたページの「新しいアクセストークン」を押す</li>
            <li>目的に「課題リマインダー」と入れ、有効期限をできるだけ先（最長30日。切れる前にこのアプリが自動で延ばします）にして「トークンを生成」を押す</li>
            <li>表示されたトークンをコピーして、このアプリに戻って下に貼り付ける</li>
          </ol>
          <details style={{ margin: '4px 0 12px' }}>
            <summary style={{ cursor: 'pointer' }}>ログインで「403」「app_not_configured_for_user」と出る時</summary>
            <p className="muted" style={{ marginTop: 6 }}>
              大学のものではないGoogleアカウント（個人のGmailなど）でログインしようとしているのが原因です。
              CanvasのログインはGoogleを通る作りで、大学のGoogleアカウント（学校のメールアドレス）でないと通れません。
              ブラウザに個人のアカウントが入っていると、そちらで進んでしまって止められます。
            </p>
            <ul className="steps">
              <li>Googleのアカウント選択で、大学のアカウントを選び直す（個人のアカウントをタップしない）</li>
              <li>
                一番確実なのは、プライベートタブで開くこと。「アドレスをコピー」を押して、Safariの「プライベート」タブ
                （Chromeならシークレットタブ）に貼り付け、大学のアカウントだけでログインする
              </li>
              <li>すでにCanvasに大学のアカウントでログインしてあるブラウザなら、ログイン画面を通らず、そのまま発行ページに入れる</li>
            </ul>
          </details>

          <label className="field">
            <span>アクセストークン</span>
            <input
              type="text"
              value={token}
              autoComplete="off"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              placeholder="ここに貼り付け"
              onChange={(e) => setToken(e.target.value)}
            />
          </label>
          <button
            className="primary"
            disabled={busy || token.trim().length < 20}
            onClick={() => void connect()}
          >
            {busy ? '確認中…' : '連携する'}
          </button>
        </>
      )}
    </div>
  )
}
