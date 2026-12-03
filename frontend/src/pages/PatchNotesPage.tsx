import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { api } from '../api'
import { formatPatchDate, patchIdFromHash, type PatchNote } from '../patchNotes'

// パッチノート。新しい順に全件を出す。通知のリンク（#<id>）で来たパッチは開いて、そこまで移動する
export default function PatchNotesPage() {
  const { hash } = useLocation()
  const target = patchIdFromHash(hash)
  const [notes, setNotes] = useState<PatchNote[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    api.patchNotes().then((n) => { if (alive) setNotes(n) }).catch(() => { if (alive) setError('パッチノートを読み込めませんでした。') })
    return () => { alive = false }
  }, [])

  useEffect(() => {
    if (notes && target) document.getElementById(`patch-${target}`)?.scrollIntoView({ block: 'start' })
  }, [notes, target])

  return (
    <>
      <header className="top"><h1>パッチノート</h1></header>
      <p className="muted" style={{ marginTop: 0 }}>アプリの更新内容です。新しい順に表示しています。</p>
      {error && <p className="error" role="alert">{error}</p>}
      {!notes && !error && <p className="muted" role="status">読み込んでいます…</p>}
      {notes?.map((n, i) => (
        <details key={n.id} id={`patch-${n.id}`} className="card" open={n.id === target || (!target && i === 0)} data-testid="patch-note">
          <summary>
            <strong>{n.title}</strong>
            <span className="muted">　{formatPatchDate(n.date)}</span>
          </summary>
          <p style={{ margin: '8px 0 4px' }}>{n.summary}</p>
          <ul style={{ margin: '4px 0 0', paddingLeft: 20 }}>
            {n.items.map((t, j) => <li key={j} style={{ margin: '4px 0' }}>{t}</li>)}
          </ul>
        </details>
      ))}
    </>
  )
}
