import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import Icon from './Icon'
import { recall, remember } from './cache'
import { currentPushState, enablePush, type PushState } from './push'

// 通知の送り先が1つもない人に、課題の一覧の上で出す案内。その場で許可できる。
// 閉じたら3日は出さない（毎回出すとじゃま、二度と出さないと届いていないことに気づけない）
const HIDDEN_KEY = 'kadai.notifyCardHiddenAt'
const HIDE_MS = 3 * 24 * 60 * 60 * 1000

export function hiddenNow(hiddenAt: string | null, now: number): boolean {
  const at = Number(hiddenAt)
  return !!hiddenAt && Number.isFinite(at) && now - at >= 0 && now - at < HIDE_MS
}

function loadHidden(): boolean {
  try {
    return hiddenNow(localStorage.getItem(HIDDEN_KEY), Date.now())
  } catch {
    return false
  }
}

export default function NotifyCard({ onEnabled }: { onEnabled: () => void }) {
  const [hidden, setHidden] = useState(loadHidden)
  const [state, setState] = useState<PushState | null>(() => recall('push-state'))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    // 覚えておき、次に開いた時は最初から出す（遅れて出ると、下の行がずれる）
    void currentPushState().then((s) => {
      remember('push-state', s)
      setState(s)
    })
  }, [])

  function hide() {
    setHidden(true)
    try {
      localStorage.setItem(HIDDEN_KEY, String(Date.now()))
    } catch {
      // 覚えられない環境では、次に開いた時にまた出る
    }
  }

  async function allow() {
    setError(null)
    setBusy(true)
    try {
      await enablePush()
      onEnabled()
    } catch (e) {
      setError(e instanceof Error ? e.message : '通知を設定できませんでした')
      setState(await currentPushState())
    } finally {
      setBusy(false)
    }
  }

  if (hidden || state === null) return null
  // 許可のボタンを押しても何も起きない状態（拒否している・ホーム画面から開いていない）は、直し方の画面へ
  const canAllow = state === 'default' || state === 'granted'
  // 課題の一覧を下へ押さないよう1行に収める。閉じる（×）と3日は出さない
  return (
    <section className="notify-line" aria-label="通知の案内">
      <Icon name="bell" size={20} />
      <span>締切の通知が届きません</span>
      {canAllow ? (
        <button className="small primary" aria-label="通知を許可する" disabled={busy} onClick={() => void allow()}>
          {busy ? '設定中…' : '許可する'}
        </button>
      ) : (
        <Link to="/settings/notify" className="btn small" aria-label="通知の許可のしかたを見る">
          許可のしかた
        </Link>
      )}
      <button className="notify-close" aria-label="あとで（3日間は出さない）" title="あとで" disabled={busy} onClick={hide}>
        <Icon name="close" size={16} />
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
