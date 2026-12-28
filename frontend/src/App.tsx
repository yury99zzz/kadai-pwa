import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react'
import { Link, Navigate, Route, Routes, useLocation, useNavigationType } from 'react-router-dom'

import { ApiError, UNAUTHORIZED_EVENT, api, type Me } from './api'
import { setSlideOwner } from './slideCache'
import { clearCache, readCache, writeCache } from './cache'
import ErrorBoundary from './ErrorBoundary'
import Icon, { type IconName } from './Icon'
import { Bridge, TABS, tabOf, useMark } from './motion'
import { refreshPushSubscription } from './push'
import { Prefetch } from './useAhead'
import { Loading } from './ui'
import AssignmentDetailPage from './pages/AssignmentDetailPage'
import LinkGatePage from './pages/LinkGatePage'
import NotifyGatePage, { asksNotify } from './pages/NotifyGatePage'
import MaterialsPage from './pages/MaterialsPage'
import HomePage from './pages/HomePage'
import PatchNotesPage from './pages/PatchNotesPage'
import CalendarPage from './pages/CalendarPage'
import NoticesPage from './pages/NoticesPage'
import MenuPage from './pages/MenuPage'
import RegisterPage from './pages/RegisterPage'
import AccountSettingsPage from './pages/AccountSettingsPage'
import CanvasSettingsPage from './pages/CanvasSettingsPage'
import NotifySettingsPage from './pages/NotifySettingsPage'
import QuizSettingsPage, { QuizConsent } from './pages/QuizSettingsPage'
import SyllabusPage, { SyllabusDetailPage } from './pages/SyllabusPage'

// 管理と小テストの画面は、使う人・使う時が限られるので、開いた時に読み込む
const AdminPage = lazy(() => import('./pages/AdminPage'))
const QuizTakePage = lazy(() => import('./pages/QuizTakePage'))
// PDF を描くライブラリ（大きい）は、PDF を開いた時だけ読み込む
const PdfViewerPage = lazy(() => import('./pages/PdfViewerPage'))
// 小テストの表示確認（開発用）。import.meta.env.DEV が false の本番ビルドでは、この行ごと取り除かれて含まれない
const QuizDemoPage = import.meta.env.DEV ? lazy(() => import('./pages/QuizDemoPage')) : null

// 下のタブ。どの画面がどのタブかは motion.tsx の TABS（例 /syllabus/2026/x は授業）。
// 選んでいる印は1つだけあり、伸びて次のタブへ移る
function BottomTabs() {
  // PDF の閲覧中は、紙面を広く使うためタブを出さない（代わりに閲覧画面の操作の帯が出る）
  const { pathname } = useLocation()
  const hidden = pathname.startsWith('/materials/view/')
  const on = tabOf(pathname)
  const mark = useRef<HTMLElement>(null)
  useMark(mark, 'a[aria-current]', `${on}${hidden}`)
  if (hidden) return null
  return (
    <>
    <i className="nav-fade" aria-hidden="true" />
    <nav className="bottom">
      <div className="nav-row">
        <i className="nav-mark" ref={mark} />
        <Tab n={0} icon="tasks" label="課題" />
        <Tab n={1} icon="calendar" label="カレンダー" />
        <Tab n={2} icon="courses" label="授業" />
        <Tab n={3} icon="menu" label="メニュー" />
      </div>
    </nav>
    </>
  )
}

function Tab({ n, icon, label }: { n: number; icon: IconName; label: string }) {
  const on = tabOf(useLocation().pathname) === n
  return (
    <Link to={TABS[n][0]} aria-current={on ? 'page' : undefined}>
      <Icon name={icon} size={24} />
      {label}
    </Link>
  )
}

export default function App() {
  const location = useLocation()
  const { pathname } = location
  const navType = useNavigationType()
  // 前回の内容があれば、確かめ終わる前にすぐ画面を出す（確かめた結果、登録が外れていたら登録画面に戻す）
  const [me, setMeState] = useState<Me | null>(() => readCache<Me>('me'))
  const [loading, setLoading] = useState(() => readCache<Me>('me') === null)
  const setMe = useCallback((next: Me | null | ((prev: Me | null) => Me | null)) => {
    setMeState((prev) => (typeof next === 'function' ? next(prev) : next))
  }, [])
  // 登録済みの人がアプリを開いたか（登録した直後は「通知を許可する」の手順があるので案内を出さない）
  const [openedRegistered, setOpenedRegistered] = useState(false)

  // 登録済みかどうかを確かめられなかった（サーバーの不調・圏外）。未登録とは区別する：
  // 登録画面を出すと、登録済みの人が新規登録と間違えやすい
  const [loadFailed, setLoadFailed] = useState(false)
  // 今の登録をサーバーで確かめ終わったか（前回の内容で出している間は false）
  const [verified, setVerified] = useState(false)

  const reload = useCallback(async () => {
    const cached = readCache<Me>('me')
    setLoading(cached === null)
    setLoadFailed(false)
    try {
      const fresh = await api.me()
      // 別の人に替わっていたら、前の人の一覧を見せない
      if (cached && cached.id !== fresh.id) clearCache()
      setSlideOwner(fresh.id)
      setMe(fresh)
      setVerified(true)
      setOpenedRegistered(true)
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setMe(null)
      // 前回の内容があれば、そのまま出しておく（各画面が、取れなかったことを出す）
      else if (cached === null) setLoadFailed(true)
    } finally {
      setLoading(false)
    }
  }, [setMe])

  // 次に開いた時のために残す。登録が外れたら、一覧なども含めて消す
  useEffect(() => {
    if (me) {
      setSlideOwner(me.id)
      writeCache('me', me)
    } else if (!loading && !loadFailed) clearCache()
  }, [me, loading, loadFailed])

  useEffect(() => {
    void reload()
  }, [reload])

  // 開いている途中で登録が外れた（別の端末で登録を削除した、サーバーのセッションが消えたなど）時は、
  // 各画面にエラーを出し続けず、登録・ログインの画面に戻す
  useEffect(() => {
    const onUnauthorized = () => setMe(null)
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
  }, [setMe])

  // 通知の送り先を、いまのアカウントに付け直す。アプリを開いた時だけでなく、登録・コードでのログインの
  // 直後にも行う（端末が前のアカウントの送り先を持ったままだと、設定には「許可済み」と出るのに、
  // サーバーには送り先がなく、通知がオフ→オンにし直すまで届かなかった）。
  // 通知がオフの案内（課題の一覧の上のカード）は、登録した直後は「通知を許可する」の手順があるので出さない
  // （出すのは、確かめ終わって、送り先が1つもない時だけ）
  const [pushOff, setPushOff] = useState(false)
  const meId = me?.id
  useEffect(() => {
    if (meId === undefined || !verified) return
    let cancelled = false
    void (async () => {
      try {
        // 付け直した時だけ、設定の「通知が届く端末：N台」も読み直す（何もしていなければ、さっきの結果で足りる）
        if (await refreshPushSubscription()) {
          const fresh = await api.me()
          if (cancelled) return
          setMe((prev) => (prev && prev.id === fresh.id ? fresh : prev))
        }
        if (!cancelled && openedRegistered) setPushOff(true)
      } catch {
        // 確かめられない時は出さない
      }
    })()
    return () => {
      cancelled = true
    }
  }, [meId, openedRegistered, verified, setMe])

  // 通知の許可の画面を済ませたか（許可した・あとで）
  const [notifyDone, setNotifyDone] = useState(false)

  // 連携や解除のあと、使える画面を切り替える
  const refreshMe = useCallback(() => {
    void api.me().then(setMe).catch(() => undefined)
  }, [setMe])

  if (loading) {
    return (
      <main className="app">
        <Loading />
      </main>
    )
  }

  if (loadFailed) {
    return (
      <main className="app">
        <header className="top">
          <h1>Strokely</h1>
        </header>
        <div className="card" id="load-failed">
          <p>読み込めませんでした。</p>
          <p className="muted">
            通信の状態が悪いか、サーバーが一時的に混んでいます。登録は消えていません。
            少し待ってから、もう一度お試しください。
          </p>
          <button className="primary" onClick={() => void reload()}>
            <Icon name="refresh" />
            もう一度読み込む
          </button>
        </div>
      </main>
    )
  }

  if (!me) {
    return (
      <main className="app">
        <RegisterPage
          onRegistered={(m) => {
            setMe(m)
            setVerified(true)
          }}
        />
      </main>
    )
  }

  if (verified && me.quiz_consent_required) {
    return <main className="app"><QuizConsent key={me.id} onChange={setMe} /></main>
  }

  if (me.canvas_required) {
    return (
      <main className="app">
        <ErrorBoundary resetKey={pathname}>
          <Routes key={me.id}>
            <Route path="/settings/account" element={<AccountSettingsPage me={me} onChange={setMe} />} />
            <Route path="*" element={<LinkGatePage onLinked={refreshMe} />} />
          </Routes>
        </ErrorBoundary>
      </main>
    )
  }

  if (!notifyDone && asksNotify()) {
    return (
      <main className="app">
        <NotifyGatePage
          onDone={() => {
            setNotifyDone(true)
            refreshMe()
          }}
        />
      </main>
    )
  }

  return (
    <>
      <Bridge location={location} type={navType} />
      <Prefetch allowed={me.is_admin || me.textbook_allowed === true} />
      <main className="app">
        <ErrorBoundary resetKey={pathname}>
        <Suspense fallback={<Loading />}>
        <Routes key={me.id}>
          <Route path="/" element={<HomePage key={me.id} pushOff={pushOff && me.push_count === 0} onPushEnabled={() => void api.me().then(setMe).catch(() => undefined)} />} />
          <Route path="/a/:id" element={<AssignmentDetailPage />} />
          <Route path="/a/:id/take" element={<QuizTakePage />} />
          {/* 前の版のコース選択の画面。受講コースは自動で決まる */}
          <Route path="/courses" element={<Navigate to="/materials" replace />} />
          <Route path="/timetable" element={<Navigate to="/calendar?view=week&q=now" replace />} />
          <Route path="/syllabus" element={<SyllabusPage />} />
          <Route path="/syllabus/:year/:code" element={<SyllabusDetailPage />} />
          <Route path="/materials" element={<MaterialsPage allowed={me.is_admin || me.textbook_allowed === true} />} />
          {QuizDemoPage && (
            <Route path="/dev/quiz" element={<QuizDemoPage />} />
          )}
          <Route path="/materials/view/:id" element={<PdfViewerPage allowed={me.is_admin || me.textbook_allowed === true} />} />
          <Route path="/patch-notes" element={<PatchNotesPage />} />
          <Route path="/menu" element={<MenuPage me={me} />} />
          <Route path="/calendar" element={<CalendarPage />} />
          <Route path="/notices" element={<NoticesPage me={me} />} />
          <Route path="/settings/notify" element={<NotifySettingsPage me={me} onChange={setMe} />} />
          <Route path="/settings/canvas" element={<CanvasSettingsPage onChange={refreshMe} />} />
          <Route path="/settings/quiz" element={<QuizSettingsPage me={me} onChange={setMe} />} />
          <Route path="/settings/account" element={<AccountSettingsPage me={me} onChange={setMe} />} />
          {/* 前の版の1枚の設定画面。前に届いた通知などから開いた時は、メニューから選んでもらう */}
          <Route path="/settings" element={<Navigate to="/menu" replace />} />
          <Route
            path="/admin"
            element={me.is_admin ? <AdminPage /> : <Navigate to="/" replace />}
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        </Suspense>
        </ErrorBoundary>
      </main>

      <BottomTabs />
    </>
  )
}
