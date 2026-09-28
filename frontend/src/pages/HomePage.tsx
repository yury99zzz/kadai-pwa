import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type Assignment } from './../api'
import { formatDue, remainingText, urgency } from './../time'

type Tab = 'pending' | 'done' | 'muted'

const TAB_LABEL: Record<Tab, string> = {
  pending: '未提出',
  done: '提出済み',
  muted: 'ミュート',
}

export default function HomePage() {
  const [tab, setTab] = useState<Tab>('pending')
  const [items, setItems] = useState<Assignment[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [refreshing, setRefreshing] = useState(false)

  const load = useCallback(
    async (which: Tab) => {
      setError(null)
      setRefreshing(true)
      try {
        setItems(await api.assignments(which))
      } catch (e) {
        setError(e instanceof Error ? e.message : '読み込めませんでした')
      } finally {
        setRefreshing(false)
      }
    },
    [],
  )

  useEffect(() => {
    void load(tab)
  }, [tab, load])

  // アプリに戻ってきたら読み直す（引っ張って更新の代わりにもなる）
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === 'visible') void load(tab)
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [tab, load])

  return (
    <>
      <header className="top">
        <h1>課題</h1>
        <button onClick={() => void load(tab)} disabled={refreshing}>
          {refreshing ? '更新中…' : '更新'}
        </button>
      </header>

      <div className="tabs">
        {(['pending', 'done', 'muted'] as Tab[]).map((t) => (
          <button key={t} aria-selected={tab === t} onClick={() => setTab(t)}>
            {TAB_LABEL[t]}
          </button>
        ))}
      </div>

      {error && <div className="error">{error}</div>}

      {items === null ? (
        <p className="muted">読み込み中…</p>
      ) : items.length === 0 ? (
        <div className="card">
          <p style={{ margin: 0 }}>
            {tab === 'pending'
              ? '未提出の課題はありません。'
              : tab === 'done'
                ? '提出済みにした課題はありません。'
                : 'ミュートした課題はありません。'}
          </p>
          {tab === 'pending' && (
            <p className="muted" style={{ marginBottom: 0 }}>
              コースを選んでいないと課題は出てきません。「コース」から選んでください。
            </p>
          )}
        </div>
      ) : (
        items.map((a) => {
          const u = urgency(a.due_at)
          return (
            <Link key={a.id} to={`/a/${encodeURIComponent(a.id)}`} className={`card ${u}`}>
              <p className="title">{a.title}</p>
              <div className="meta">
                <span className={`due ${u}`}>{formatDue(a.due_at)}</span>
                {a.due_at && <span>{remainingText(a.due_at)}</span>}
                <span>{a.course_name}</span>
                {a.form_urls.length > 0 && <span>📝 フォームあり</span>}
              </div>
            </Link>
          )
        })
      )}
    </>
  )
}
