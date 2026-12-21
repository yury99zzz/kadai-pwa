import { Suspense, lazy, useCallback, useEffect, useState } from 'react'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'

import { ApiError, UNAUTHORIZED_EVENT, api, type Me } from './api'
import ErrorBoundary from './ErrorBoundary'
import Icon, { type IconName } from './Icon'
import { refreshPushSubscription } from './push'
import { Loading } from './ui'
import AssignmentDetailPage from './pages/AssignmentDetailPage'
import CoursesPage from './pages/CoursesPage'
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
import SyllabusPage, { SyllabusDetailPage } from './pages/SyllabusPage'
import TimetablePage from './pages/TimetablePage'

// 管理と小テストの画面は、使う人・使う時が限られるので、開いた時に読み込む
const AdminPage = lazy(() => import('./pages/AdminPage'))
const QuizTakePage = lazy(() => import('./pages/QuizTakePage'))
// PDF を描くライブラリ（大きい）は、PDF を開いた時だけ読み込む
const PdfViewerPage = lazy(() => import('./pages/PdfViewerPage'))
// 小テストの表示確認（開発用）。import.meta.env.DEV が false の本番ビルドでは、この行ごと取り除かれて含まれない
const QuizDemoPage = import.meta.env.DEV ? lazy(() => import('./pages/QuizDemoPage')) : null

// 下のタブ。match のどれかと同じか、その下の画面（例 /syllabus/2026/x）を開いている間は光らせる
function Tab({ to, match, icon, label }: { to: string; match: string[]; icon: IconName; label: string }) {
  const { pathname } = useLocation()
  const on = match.some((m) => pathname === m || (m !== '/' && pathname.startsWith(m + '/')))
  return (
    <Link to={to} aria-current={on ? 'page' : undefined}>
      <Icon name={icon} size={24} />
      {label}
    </Link>
  )
}

export default function App() {
  const { pathname } = useLocation()
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)
  // 登録済みの人がアプリを開いたか（登録した直後は「通知を許可する」の手順があるので案内を出さない）
  const [openedRegistered, setOpenedRegistered] = useState(false)

  // 登録済みかどうかを確かめられなかった（サーバーの不調・圏外）。未登録とは区別する：
  // 登録画面を出すと、登録済みの人が招待コードで登録し直して別のアカウントができてしまう
  const [loadFailed, setLoadFailed] = useState(false)

  const reload = useCallback(async () => {
    setLoading(true)
    setLoadFailed(false)
    try {
      setMe(await api.me())
      setOpenedRegistered(true)
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setMe(null)
      else setLoadFailed(true)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void reload()
  }, [reload])

  // 開いている途中で登録が外れた（別の端末で登録を削除した、サーバーのセッションが消えたなど）時は、
  // 各画面にエラーを出し続けず、登録・ログインの画面に戻す
  useEffect(() => {
    const onUnauthorized = () => setMe(null)
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
  }, [])

  // 通知の送り先を、いまのアカウントに付け直す。アプリを開いた時だけでなく、登録・コードでのログインの
  // 直後にも行う（端末が前のアカウントの送り先を持ったままだと、設定には「許可済み」と出るのに、
  // サーバーには送り先がなく、通知がオフ→オンにし直すまで届かなかった）。
  // 通知がオフの案内（課題の一覧の上のカード）は、登録した直後は「通知を許可する」の手順があるので出さない
  const [pushOff, setPushOff] = useState(false)
  const meId = me?.id
  useEffect(() => {
    if (meId === undefined) return
    let cancelled = false
    void (async () => {
      try {
        await refreshPushSubscription()
        const fresh = await api.me()
        if (cancelled) return
        // 設定の「登録済みの端末：N台」も、付け直した結果に合わせる
        setMe((prev) => (prev && prev.id === fresh.id ? fresh : prev))
        if (openedRegistered) setPushOff(fresh.push_count === 0)
      } catch {
        // 確かめられない時は出さない
      }
    })()
    return () => {
      cancelled = true
    }
  }, [meId, openedRegistered])

  if (loading) {
    return (
      <div className="app">
        <Loading />
      </div>
    )
  }

  if (loadFailed) {
    return (
      <div className="app">
        <header className="top">
          <h1>課題リマインダー</h1>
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
      </div>
    )
  }

  if (!me) {
    return (
      <div className="app">
        <RegisterPage onRegistered={setMe} />
      </div>
    )
  }

  return (
    <>
      <div className="app">
        <ErrorBoundary resetKey={pathname}>
        <Suspense fallback={<Loading />}>
        <Routes>
          <Route path="/" element={<HomePage pushOff={pushOff && me.push_count === 0} onPushEnabled={() => void api.me().then(setMe).catch(() => undefined)} />} />
          <Route path="/a/:id" element={<AssignmentDetailPage />} />
          <Route path="/a/:id/take" element={<QuizTakePage />} />
          <Route path="/courses" element={<CoursesPage />} />
          <Route path="/timetable" element={<TimetablePage />} />
          <Route path="/syllabus" element={<SyllabusPage />} />
          <Route path="/syllabus/:year/:code" element={<SyllabusDetailPage />} />
          <Route path="/materials" element={<MaterialsPage />} />
          {QuizDemoPage && (
            <Route path="/dev/quiz" element={<QuizDemoPage />} />
          )}
          <Route path="/materials/view/:id" element={<PdfViewerPage />} />
          <Route path="/patch-notes" element={<PatchNotesPage />} />
          <Route path="/menu" element={<MenuPage me={me} />} />
          <Route path="/calendar" element={<CalendarPage />} />
          <Route path="/notices" element={<NoticesPage me={me} />} />
          <Route path="/settings/notify" element={<NotifySettingsPage me={me} onChange={setMe} />} />
          <Route path="/settings/canvas" element={<CanvasSettingsPage me={me} onChange={setMe} />} />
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
      </div>

      <nav className="bottom">
        <Tab to="/" match={['/', '/a']} icon="tasks" label="課題" />
        <Tab to="/calendar" match={['/calendar', '/timetable']} icon="calendar" label="カレンダー" />
        <Tab to="/materials" match={['/materials', '/courses', '/syllabus']} icon="courses" label="授業" />
        <Tab to="/menu" match={['/menu', '/settings', '/patch-notes', '/admin', '/notices']} icon="menu" label="メニュー" />
      </nav>
    </>
  )
}
