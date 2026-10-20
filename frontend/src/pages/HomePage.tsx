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

// 課題の詳細から戻った時に、直前のタブ（提出済みなど）を開く。アプリを閉じるとリセット（未提出に戻る）
const TAB_KEY = 'kadai.home.tab'

function loadTab(): Tab {
  try {
    const v = sessionStorage.getItem(TAB_KEY)
    if (v === 'pending' || v === 'done' || v === 'muted') return v
  } catch {
    // 覚えられない環境では未提出から
  }
  return 'pending'
}

export default function HomePage() {
  const [tab, setTabState] = useState<Tab>(loadTab)
  const setTab = (t: Tab) => {
    setTabState(t)
    try {
      sessionStorage.setItem(TAB_KEY, t)
    } catch {
      // 覚えられなくても動く
    }
  }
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

  // Canvas と連携している人は、自分の分を Canvas から取り直す（サーバー側で2分に1回まで）。
  // 取れたら一覧を読み直す。連携していなければ何もしない
  const refreshFromCanvas = useCallback(
    async (which: Tab) => {
      try {
        const r = await api.canvasRefresh()
        if (r.refreshed) await load(which)
      } catch {
        // 取れなくても一覧はそのまま使える
      }
    },
    [load],
  )

  useEffect(() => {
    void load(tab)
  }, [tab, load])

  // 開いた時の1回だけ。開いているタブの一覧を読み直す（以前は常に未提出を読み直していた）
  useEffect(() => {
    void refreshFromCanvas(loadTab())
  }, [refreshFromCanvas])

  // アプリに戻ってきたら読み直す（引っ張って更新の代わりにもなる）
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === 'visible') {
        void load(tab)
        void refreshFromCanvas(tab)
      }
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [tab, load, refreshFromCanvas])

  return (
    <>
      <header className="top">
        <h1>課題</h1>
        <button
          onClick={() => {
            void load(tab)
            void refreshFromCanvas(tab)
          }}
          disabled={refreshing}
        >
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
                {a.done_by_canvas && <span className="badge ok">Canvasで提出済み</span>}
                {a.canvas_unsubmitted && <span className="badge warn">Canvasでは未提出</span>}
              </div>
            </Link>
          )
        })
      )}
    </>
  )
}
