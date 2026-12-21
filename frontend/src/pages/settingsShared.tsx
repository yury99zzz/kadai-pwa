// 設定の3つの画面（通知・Canvas連携・アカウント）で共通の、保存と結果の表示
import { useEffect, useState } from 'react'

import { api, type Me } from './../api'

export type Saver = ReturnType<typeof useSaver>

export function useSaver(onChange: (me: Me) => void) {
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // 「保存しました」などは4秒で消す（エラーは、次の操作かタップまで残す）
  useEffect(() => {
    if (!notice) return
    const t = window.setTimeout(() => setNotice(null), 4000)
    return () => window.clearTimeout(t)
  }, [notice])

  /** 1つの操作を行い、結果を画面の下に出す。done は成功した時の文（出さないなら null） */
  async function run(action: () => Promise<void>, done: string | null, failed: string): Promise<boolean> {
    setError(null)
    setNotice(null)
    setBusy(true)
    try {
      await action()
      setNotice(done)
      return true
    } catch (e) {
      setError(e instanceof Error ? e.message : failed)
      return false
    } finally {
      setBusy(false)
    }
  }

  const patch = (body: Partial<Me>) =>
    run(async () => onChange(await api.patchMe(body)), '保存しました。', '保存できませんでした')

  // 結果は画面の下に浮かせて出す。上に出すと、下のほうの項目を変えた時に見えず、画面もずれる
  const toast = (error || notice) && (
    <div className="toast-area">
      {error ? (
        <div className="error toast" role="alert" onClick={() => setError(null)}>
          {error}
        </div>
      ) : (
        <div className="notice toast" role="status" onClick={() => setNotice(null)}>
          {notice}
        </div>
      )}
    </div>
  )

  return { busy, run, patch, toast }
}
