import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { api, type LatestMaterial } from './api'
import Icon from './Icon'

/**
 * 「最新の資料」の1行。PDF はアプリの中で開く。PowerPoint は画面に出せないので、
 * 取り出してから「保存・共有」を出す（利用者の操作の直後でないと共有画面を開けないため2段）。
 */
export default function LatestFile({ file, className, children }: { file: LatestMaterial; className: string; children: ReactNode }) {
  const [fetched, setFetched] = useState<{ file: File; url: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => () => {
    if (fetched) URL.revokeObjectURL(fetched.url)
  }, [fetched])

  if (!/\.pptx?$/i.test(file.name)) {
    return (
      <Link className={className} to={`/materials/view/${file.id}?k=backup&n=${encodeURIComponent(file.name)}`}>
        {children}
        <Icon name="chevronRight" className="chev" />
      </Link>
    )
  }

  async function open() {
    if (fetched) {
      if (typeof navigator.canShare === 'function' && navigator.canShare({ files: [fetched.file] })) {
        await navigator.share({ files: [fetched.file] }).catch(() => undefined)
      } else {
        const a = document.createElement('a')
        a.href = fetched.url
        a.download = fetched.file.name
        a.click()
      }
      return
    }
    setBusy(true)
    setError(null)
    try {
      const got = await api.downloadBackup(file.id, file.name)
      setFetched({ file: got, url: URL.createObjectURL(got) })
    } catch (e) {
      setError(e instanceof Error ? e.message : '取り出せませんでした')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <button type="button" className={`${className} latest-button`} disabled={busy} onClick={() => void open()}>
        {children}
        <span className="badge">{busy ? '取り出し中…' : fetched ? '保存・共有' : '取り出す'}</span>
      </button>
      {error && <div className="error">{error}</div>}
    </>
  )
}
