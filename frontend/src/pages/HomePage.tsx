import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type Assignment } from './../api'
import Icon from './../Icon'
import NotifyCard from './../NotifyCard'
import { dueParts, remainingText, urgency } from './../time'
import { Empty, LoadError, Loading, PageHeader } from './../ui'

type Tab = 'pending' | 'done' | 'muted'

const TAB_LABEL: Record<Tab, string> = {
  pending: '未提出',
  done: '提出済み',
  muted: 'ミュート',
}

// 課題の詳細から戻った時に、直前のタブ（提出済みなど）を開く。アプリを閉じるとリセット（未提出に戻る）
const TAB_KEY = 'kadai.home.tab'
const OVERDUE_OPEN_KEY = 'kadai.home.overdueOpen'
const PAST_OPEN_KEY = 'kadai.home.pastOpen'

function loadTab(): Tab {
  try {
    const v = sessionStorage.getItem(TAB_KEY)
    if (v === 'pending' || v === 'done' || v === 'muted') return v
  } catch {
    // 覚えられない環境では未提出から
  }
  return 'pending'
}

// 詳細から戻った時に、前に見ていた一覧とスクロールの位置をすぐ出す。
// 以前は戻るたびに一覧が空（読み込み中）から始まり、ページが一度短くなってから伸びたので、
// iPhone でスクロール位置の復元と重なって、画面の上半分や全体が空白のまま描かれないことがあった
const listCache: Partial<Record<Tab, Assignment[]>> = {}
const SCROLL_KEY = 'kadai.home.scroll.'

function loadScroll(tab: Tab): number {
  try {
    return Number(sessionStorage.getItem(SCROLL_KEY + tab)) || 0
  } catch {
    return 0
  }
}

export default function HomePage({ pushOff, onPushEnabled }: { pushOff: boolean; onPushEnabled: () => void }) {
  const [tab, setTabState] = useState<Tab>(loadTab)
  // 今開いているタブ。読み込みの返事が遅れて届いた時に、別のタブの一覧を上書きしないための印
  const tabRef = useRef<Tab>(tab)
  // 読み込み中の数。古い読み込みが終わっただけで「更新中」が消えないようにする
  const inflight = useRef(0)
  const setTab = (t: Tab) => {
    tabRef.current = t
    setTabState(t)
    // タブを替えたら、そのタブの前の一覧（なければ空）に替える。上までスクロールして始める
    setItems(listCache[t] ?? null)
    window.scrollTo(0, 0)
    try {
      sessionStorage.setItem(TAB_KEY, t)
    } catch {
      // 覚えられなくても動く
    }
  }
  const [items, setItems] = useState<Assignment[] | null>(() => listCache[loadTab()] ?? null)
  const [error, setError] = useState<string | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  // 「締切を過ぎた未提出」を開いているか。詳細から戻った時も同じ状態にする
  const [overdueOpen, setOverdueOpenState] = useState(() => {
    try {
      return sessionStorage.getItem(OVERDUE_OPEN_KEY) === '1'
    } catch {
      return false
    }
  })
  const setOverdueOpen = (open: boolean) => {
    setOverdueOpenState(open)
    try {
      sessionStorage.setItem(OVERDUE_OPEN_KEY, open ? '1' : '0')
    } catch {
      // 覚えられなくても動く
    }
  }

  // 「過去のQ」の折りたたみを開いているか（締切を過ぎた未提出とは別に覚える）
  const [pastOpen, setPastOpenState] = useState(() => {
    try {
      return sessionStorage.getItem(PAST_OPEN_KEY) === '1'
    } catch {
      return false
    }
  })
  const setPastOpen = (open: boolean) => {
    setPastOpenState(open)
    try {
      sessionStorage.setItem(PAST_OPEN_KEY, open ? '1' : '0')
    } catch {
      // 覚えられなくても動く
    }
  }

  const load = useCallback(
    async (which: Tab) => {
      setError(null)
      inflight.current += 1
      setRefreshing(true)
      try {
        const fresh = await api.assignments(which)
        listCache[which] = fresh
        // 返事を待つ間に別のタブへ替えていたら、そのタブの一覧は上書きしない（次に開いた時にキャッシュを使う）
        if (tabRef.current === which) setItems(fresh)
      } catch (e) {
        if (tabRef.current === which) setError(e instanceof Error ? e.message : '読み込めませんでした')
      } finally {
        inflight.current -= 1
        setRefreshing(inflight.current > 0)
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

  // スクロールの位置を覚えておく（戻った時に同じ所を出す）。ブラウザ任せの復元は、一覧が空の間に
  // 位置が決まってしまうので使わない
  useEffect(() => {
    const prev = window.history.scrollRestoration
    window.history.scrollRestoration = 'manual'
    const onScroll = () => {
      try {
        sessionStorage.setItem(SCROLL_KEY + tab, String(window.scrollY))
      } catch {
        // 覚えられなくても動く
      }
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.history.scrollRestoration = prev
    }
  }, [tab])

  // 前の一覧がある状態で開いた時（詳細から戻った時）は、描く前に位置を戻す。
  // 戻したあとに1pxだけ動かして、iPhone に描き直させる
  const restored = useRef(false)
  useLayoutEffect(() => {
    if (restored.current || items === null) return
    restored.current = true
    const y = loadScroll(tab)
    if (y > 0) {
      window.scrollTo(0, y)
      requestAnimationFrame(() => {
        window.scrollBy(0, 1)
        window.scrollBy(0, -1)
      })
    }
  }, [items, tab])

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

  // 未提出タブでは、締切を過ぎたものを下に折りたたむ。締切の古い順のまま上に並べると、
  // 終わったQの出しそびれが溜まって、これからの課題が下に押しやられる。
  // 新しく過ぎたものを上に（サーバーは古い順で返すので逆にする）
  // 終わったQ・前年度以前のコースの分は、さらに別の折りたたみに分ける（記録は残し、表示だけ絞る）。
  // これからの締切は、過去のQのコースでも見落とさないよう普通に出す
  const isOverdue = (a: Assignment) => tab === 'pending' && urgency(a.due_at) === 'overdue'
  const all = items ?? []
  const upcoming = all.filter((a) => !isOverdue(a) && !(tab !== 'pending' && a.is_past))
  const overdue = all.filter((a) => isOverdue(a) && !a.is_past).reverse()
  const past = all.filter((a) => a.is_past && (tab !== 'pending' || isOverdue(a))).reverse()
  const pastLabel =
    tab === 'pending' ? '過去のQの未提出' : tab === 'done' ? '過去のQの提出済み' : '過去のQのミュート'

  return (
    <>
      <PageHeader
        title="課題"
        action={
          <button
            className={`icon-btn${refreshing ? ' spinning' : ''}`}
            aria-label={refreshing ? '更新中' : '更新'}
            title="更新"
            onClick={() => {
              void load(tab)
              void refreshFromCanvas(tab)
            }}
            disabled={refreshing}
          >
            <Icon name="refresh" size={20} />
          </button>
        }
      />

      {pushOff && <NotifyCard onEnabled={onPushEnabled} />}

      <div className="tabs" role="tablist">
        {(['pending', 'done', 'muted'] as Tab[]).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
            {TAB_LABEL[t]}
          </button>
        ))}
      </div>

      {error && <LoadError message={error} onRetry={() => void load(tab)} />}

      {items === null ? (
        !error && <Loading />
      ) : items.length === 0 ? (
        <Empty
          icon={tab === 'muted' ? 'mute' : 'tasks'}
          action={
            tab === 'pending' && (
              <p className="muted">
                コースを選んでいないと課題は出てきません。<Link to="/courses">受講するコースを選ぶ</Link>
              </p>
            )
          }
        >
          {tab === 'pending'
            ? '未提出の課題はありません。'
            : tab === 'done'
              ? '提出済みにした課題はありません。'
              : 'ミュートした課題はありません。'}
        </Empty>
      ) : (
        <>
          {upcoming.map((a) => (
            <AssignmentCard key={a.id} a={a} />
          ))}
          {upcoming.length === 0 && (overdue.length > 0 || past.length > 0) && (
            <Empty icon={tab === 'muted' ? 'mute' : 'tasks'}>
              {tab === 'pending'
                ? 'これから締切の課題はありません。'
                : tab === 'done'
                  ? '今のQの提出済みはありません。'
                  : '今のQのミュートはありません。'}
            </Empty>
          )}
          {overdue.length > 0 && (
            <details
              className="fold"
              id="overdue-fold"
              open={overdueOpen}
              onToggle={(e) => setOverdueOpen((e.target as HTMLDetailsElement).open)}
            >
              <summary>締切を過ぎた未提出（{overdue.length}件）</summary>
              {overdue.map((a) => (
                <AssignmentCard key={a.id} a={a} />
              ))}
            </details>
          )}
          {past.length > 0 && (
            <details
              className="fold"
              id="past-fold"
              open={pastOpen}
              onToggle={(e) => setPastOpen((e.target as HTMLDetailsElement).open)}
            >
              <summary>
                {pastLabel}（{past.length}件）
              </summary>
              {past.map((a) => (
                <AssignmentCard key={a.id} a={a} />
              ))}
            </details>
          )}
        </>
      )}
    </>
  )
}

// 課題のカード。左に締切の「時刻の柱」（日付・曜日と時刻）、右に題名・残り・コース・タグ
function AssignmentCard({ a }: { a: Assignment }) {
  const u = urgency(a.due_at)
  const d = a.due_at ? dueParts(a.due_at) : null
  return (
    <Link to={`/a/${encodeURIComponent(a.id)}`} className={`card task ${u}`}>
      <span className="when">
        {d ? (
          <>
            <b>{d.date}</b>
            <small>
              {d.weekday} {d.time}
            </small>
          </>
        ) : (
          <small>締切なし</small>
        )}
      </span>
      <span className="task-body">
        <span className="title">{a.title}</span>
        <span className="meta">
          {a.due_at && <span className={`due ${u}`}>{remainingText(a.due_at)}</span>}
          <span>{a.course_name}</span>
          {a.quiz_kind && <span className="badge">小テスト</span>}
          {a.form_urls.length > 0 && <span className="badge">フォームあり</span>}
          {a.done_by_canvas && <span className="badge ok">Canvasで提出済み</span>}
          {a.canvas_unsubmitted && <span className="badge warn">Canvasでは未提出</span>}
        </span>
      </span>
    </Link>
  )
}
