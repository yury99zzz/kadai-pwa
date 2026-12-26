import { useState } from 'react'

import { enablePush, pushSupported } from '../push'
import { PageHeader } from '../ui'

// 通知の許可を一度も聞いていない端末で、最初に出す画面。許可するか「あとで」を選ぶと先へ進む
const SKIP_KEY = 'kadai.notifyGateSkipped'

export function asksNotify(): boolean {
  try {
    return pushSupported() && Notification.permission === 'default' && localStorage.getItem(SKIP_KEY) !== '1'
  } catch {
    return false
  }
}

export default function NotifyGatePage({ onDone }: { onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function skip() {
    try {
      localStorage.setItem(SKIP_KEY, '1')
    } catch {
      // 覚えられない環境では、次に開いた時にまた聞く
    }
    onDone()
  }

  async function allow() {
    setBusy(true)
    setError(null)
    try {
      await enablePush()
      onDone()
    } catch (e) {
      setError(e instanceof Error ? e.message : '通知を設定できませんでした')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader title="通知を許可してください" />
      <p className="muted">締切の前に、この端末へ知らせます。許可しないと、締切のお知らせは届きません。</p>
      {error && <div className="error">{error}</div>}
      <button className="primary" style={{ width: '100%' }} disabled={busy} onClick={() => void allow()}>
        通知を許可する
      </button>
      <p>
        <button type="button" onClick={skip}>
          あとで
        </button>
      </p>
    </>
  )
}
