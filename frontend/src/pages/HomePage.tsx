import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { dayHeading, groupByDay, todayRows } from './../agenda'
import { api, type Assignment, type CalendarClass, type CalendarEvent } from './../api'
import { readCache, writeCache } from './../cache'
import { todayJst } from './../calendarDates'
import Icon from './../Icon'
import NotifyCard from './../NotifyCard'
import SetupCard, { inSetup } from './../SetupCard'
import { dueParts, nowMinutesJst, remainingText, urgency } from './../time'
import { Empty, LoadError, Loading, PageHeader } from './../ui'
import { useToday } from './../useToday'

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
  // アプリを開いた直後は、前回の未提出の一覧をこの端末から出しておき、取れたら置き換える
  const [items, setItems] = useState<Assignment[] | null>(
    () => listCache[loadTab()] ?? (loadTab() === 'pending' ? readCache<Assignment[]>('pending') : null),
  )
  const [error, setError] = useState<string | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  // 登録した直後の人には、通知の案内の代わりに「はじめの設定」を出す
  const [setup, setSetup] = useState(inSetup)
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
        if (which === 'pending') writeCache('pending', fresh)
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

  // 一覧の丸いボタンで提出済みにする。押し間違いはその場で戻せる
  const [justDone, setJustDone] = useState<Assignment | null>(null)
  useEffect(() => {
    if (!justDone) return
    const t = window.setTimeout(() => setJustDone(null), 6000)
    return () => window.clearTimeout(t)
  }, [justDone])

  async function mark(a: Assignment, done: boolean) {
    setError(null)
    setJustDone(done ? a : null)
    // 先に画面から外す（戻す時は読み直しで元の位置に入る）
    if (done) {
      const next = (listCache.pending ?? all).filter((x) => x.id !== a.id)
      listCache.pending = next
      if (tabRef.current === 'pending') setItems(next)
    }
    try {
      await api.setDone(a.id, done)
    } catch (e) {
      setJustDone(null)
      setError(e instanceof Error ? e.message : '変更できませんでした')
    }
    delete listCache.done
    await load(tabRef.current)
  }
  const onDone = tab === 'pending' ? (a: Assignment) => void mark(a, true) : undefined

  // 未提出のタブは日ごとにまとめる。今日だけは、これからの授業と予定も時刻順に混ぜて1本で出す
  const today = todayJst()
  const todayInfo = useToday()
  const groups = tab === 'pending' ? groupByDay(upcoming) : []
  const todayList = tab === 'pending' ? todayRows(todayInfo, groups.find((g) => g.day === today)?.items ?? [], nowMinutesJst()) : []
  const days = (
    <>
      {todayList.length > 0 && (
        <DaySection day={today} today={today}>
          {todayList.map((r) =>
            r.kind === 'task' ? (
              <TaskRow key={r.item.id} a={r.item} onDone={onDone} timeOnly />
            ) : r.kind === 'class' ? (
              <ClassRow key={`c${r.item.period_no}-${r.item.course_id}-${r.item.status}`} c={r.item} />
            ) : (
              <EventRow key={`e${r.item.id}`} e={r.item} />
            ),
          )}
        </DaySection>
      )}
      {groups
        .filter((g) => g.day !== today)
        .map((g) => (
          <DaySection key={g.day ?? 'none'} day={g.day} today={today}>
            {g.items.map((a) => (
              <TaskRow key={a.id} a={a} onDone={onDone} timeOnly />
            ))}
          </DaySection>
        ))}
    </>
  )

  return (
    <>
      {justDone && (
        <div className="toast-area">
          <div className="notice toast undo" role="status">
            <span>「{justDone.title}」を提出済みにしました。</span>
            <button className="small" onClick={() => void mark(justDone, false)}>
              元に戻す
            </button>
          </div>
        </div>
      )}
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

      {setup ? (
        <SetupCard onClose={() => setSetup(false)} />
      ) : (
        pushOff && <NotifyCard onEnabled={onPushEnabled} />
      )}

      <div className="tabs" role="tablist">
        {(['pending', 'done', 'muted'] as Tab[]).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
            {TAB_LABEL[t]}
          </button>
        ))}
      </div>

      {error && (
        <LoadError
          message={items ? `${error}（下は前回の内容です）` : error}
          onRetry={() => void load(tab)}
        />
      )}

      {days}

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
          {tab !== 'pending' && upcoming.length > 0 && (
            <ul className="card list">
              {upcoming.map((a) => (
                <TaskRow key={a.id} a={a} />
              ))}
            </ul>
          )}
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
              <ul className="card list">
                {overdue.map((a) => (
                  <TaskRow key={a.id} a={a} onDone={onDone} />
                ))}
              </ul>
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
              <ul className="card list">
                {past.map((a) => (
                  <TaskRow key={a.id} a={a} onDone={onDone} />
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </>
  )
}

function DaySection({ day, today, children }: { day: string | null; today: string; children: ReactNode }) {
  const { label, after } = dayHeading(day, today)
  return (
    <section className="day">
      <h2 className="day-head">
        {label}
        {after && <small>{after}</small>}
      </h2>
      <ul className="card list">{children}</ul>
    </section>
  )
}

// 課題の1行。左に締切の「時刻の柱」、中に題名・コース・タグ・残り時間、右に提出済みの丸いボタン。
// 日ごとの一覧では日付が見出しにあるので、柱は時刻だけ。残り時間は24時間以内だけ出す
function TaskRow({ a, onDone, timeOnly }: { a: Assignment; onDone?: (a: Assignment) => void; timeOnly?: boolean }) {
  // 提出済みのものは、締切が近くても急がせる色を付けない
  const u = a.done ? 'done' : urgency(a.due_at)
  const d = a.due_at ? dueParts(a.due_at) : null
  const showLeft = !a.done && !!a.due_at && (u === 'soon' || (!timeOnly && u !== 'overdue'))
  return (
    <li className={`task ${u}`}>
      <Link to={`/a/${encodeURIComponent(a.id)}`} className="task-link">
        {(d || !timeOnly) && (
          <span className="when">
            {!d ? (
              <small>締切なし</small>
            ) : timeOnly ? (
              <b>{d.time}</b>
            ) : (
              <>
                <b>{d.date}</b>
                <small>
                  {d.weekday} {d.time}
                </small>
              </>
            )}
          </span>
        )}
        <span className="task-body">
          <span className="title">{a.title}</span>
          <span className="meta">
            <span>{a.course_name}</span>
            {a.done && <span className="badge ok">{a.done_by_canvas ? 'Canvasで提出済み' : '提出済み'}</span>}
            {a.quiz_kind && <span className="badge">小テスト</span>}
            {a.form_urls.length > 0 && <span className="badge">フォームあり</span>}
            {a.canvas_unsubmitted && <span className="badge warn">Canvasでは未提出</span>}
          </span>
          {showLeft && <span className={`task-left due ${u}`}>{remainingText(a.due_at)}</span>}
        </span>
      </Link>
      {onDone && (
        <button className="task-check" aria-label={`「${a.title}」を提出済みにする`} title="提出済みにする" onClick={() => onDone(a)}>
          <span>
            <Icon name="check" size={16} />
          </span>
        </button>
      )}
    </li>
  )
}

function ClassRow({ c }: { c: CalendarClass }) {
  return (
    <li className={`task plan ${c.status}`}>
      <Link to="/calendar?view=day" className="task-link">
        <span className="when">{c.start && <b>{c.start}</b>}</span>
        <span className="task-body">
          <span className="title">{c.name.replace(/\([1-4]Q\)$/, '')}</span>
          <span className="meta">
            {c.status === 'cancelled' ? (
              <span className="cal-tag cancel">休講</span>
            ) : (
              <>
                {c.status === 'makeup' && <span className="cal-tag makeup">補講</span>}
                {c.room_changed && <span className="cal-tag change">教室変更</span>}
              </>
            )}
            {c.period_no > 0 && <span>{c.period_no}限</span>}
            {c.status !== 'cancelled' && c.rooms && <span className="room">{c.rooms}</span>}
          </span>
        </span>
      </Link>
    </li>
  )
}

function EventRow({ e }: { e: CalendarEvent }) {
  return (
    <li className="task plan">
      <Link to="/calendar?view=day" className="task-link">
        <span className="when">{e.start_time ? <b>{e.start_time}</b> : <small>終日</small>}</span>
        <span className="task-body">
          <span className="title">{e.title}</span>
          {e.place && (
            <span className="meta">
              <span>{e.place}</span>
            </span>
          )}
        </span>
      </Link>
    </li>
  )
}
