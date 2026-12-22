import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { api } from '../api'
import { formatPatchDate, patchIdFromHash, type PatchNote } from '../patchNotes'
import { LoadError, Loading, PageHeader } from '../ui'

// パッチノート。新しい順に全件を出す。通知のリンク（#<id>）で来たパッチは開いて、そこまで移動する
export default function PatchNotesPage() {
  const { hash } = useLocation()
  const target = patchIdFromHash(hash)
  const [notes, setNotes] = useState<PatchNote[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let alive = true
    setError('')
    api.patchNotes().then((n) => { if (alive) setNotes(n) }).catch(() => { if (alive) setError('パッチノートを読み込めませんでした。') })
    return () => { alive = false }
  }, [attempt])

  useEffect(() => {
    if (notes && target) document.getElementById(`patch-${target}`)?.scrollIntoView({ block: 'start' })
  }, [notes, target])

  return (
    <>
      <PageHeader title="パッチノート" back={{ to: '/menu', label: 'メニュー' }} />
      <p className="muted">アプリの更新内容です。新しい順に表示しています。</p>
      {error && <LoadError message={error} onRetry={() => setAttempt((n) => n + 1)} />}
      {!notes && !error && <Loading />}
      {notes?.map((n, i) => (
        <details key={n.id} id={`patch-${n.id}`} className="card" open={n.id === target || (!target && i === 0)} data-testid="patch-note">
          <summary className="fold-title">
            <span>
              {n.title}
              <small className="patch-date">{formatPatchDate(n.date)}</small>
            </span>
          </summary>
          <p className="patch-summary">{n.summary}</p>
          <ul className="patch-items">
            {n.items.map((t, j) => <li key={j}>{t}</li>)}
          </ul>
        </details>
      ))}
    </>
  )
}
