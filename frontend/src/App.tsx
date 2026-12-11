import { Suspense, lazy, useCallback, useEffect, useState } from 'react'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'

import { ApiError, UNAUTHORIZED_EVENT, api, type Me } from './api'
import NotifyBanner from './NotifyBanner'
import { refreshPushSubscription } from './push'
import AdminPage from './pages/AdminPage'
import AssignmentDetailPage from './pages/AssignmentDetailPage'
import QuizTakePage from './pages/QuizTakePage'
import CoursesPage from './pages/CoursesPage'
import MaterialsPage from './pages/MaterialsPage'
import HomePage from './pages/HomePage'
import PatchNotesPage from './pages/PatchNotesPage'
import CalendarPage from './pages/CalendarPage'
import NoticesPage from './pages/NoticesPage'
import MenuPage from './pages/MenuPage'
import RegisterPage from './pages/RegisterPage'
import SettingsPage from './pages/SettingsPage'
import SyllabusPage, { SyllabusDetailPage } from './pages/SyllabusPage'
import TimetablePage from './pages/TimetablePage'

// PDF を描くライブラリ（大きい）は、解答表示版を開いた時だけ読み込む
const PdfViewerPage = lazy(() => import('./pages/PdfViewerPage'))
// 小テストの表示確認（開発用）。import.meta.env.DEV が false の本番ビルドでは、この行ごと取り除かれて含まれない
const QuizDemoPage = import.meta.env.DEV ? lazy(() => import('./pages/QuizDemoPage')) : null

const NAV_ICONS: Record<string, JSX.Element> = {
  tasks: (
    <>
      <rect x="5" y="4" width="14" height="17" rx="2" /><path d="M9 4V3h6v1" /><path d="M9 13l2 2 4-4" />
    </>
  ),
  timetable: (
    <>
      <rect x="3" y="5" width="18" height="16" rx="2" /><path d="M3 10h18M8 3v4M16 3v4" />
    </>
  ),
  courses: (
    <>
      <path d="M2 9l10-5 10 5-10 5z" /><path d="M6 11v5c0 1.5 2.7 3 6 3s6-1.5 6-3v-5M22 9v6" />
    </>
  ),
  syllabus: (
    <>
      <circle cx="11" cy="11" r="7" /><path d="M20 20l-4-4" />
    </>
  ),
  materials: (
    <>
      <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5M9 13h6M9 17h6" />
    </>
  ),
  settings: (
    <>
      <path d="M4 7h10M18 7h2M4 17h2M10 17h10" /><circle cx="16" cy="7" r="2" /><circle cx="8" cy="17" r="2" />
    </>
  ),
  menu: (
    <>
      <path d="M4 7h16M4 12h16M4 17h16" />
    </>
  ),
  admin: (
    <>
      <path d="M12 3l8 3v6c0 4.5-3.2 7.8-8 9-4.8-1.2-8-4.5-8-9V6z" /><path d="M9 12l2 2 4-4" />
    </>
  ),
}

// 下の移動バーのアイコン（線の太さ・角・色（currentColor）をそろえた自前のSVG）
function NavIcon({ name }: { name: keyof typeof NAV_ICONS }) {
  return (
    <span className="icon" aria-hidden="true">
      <svg viewBox="0 0 24 24" focusable="false">
        {NAV_ICONS[name]}
      </svg>
    </span>
  )
}

// 下のタブ。match のどれかと同じか、その下の画面（例 /syllabus/2026/x）を開いている間は光らせる
function Tab({ to, match, icon, label }: { to: string; match: string[]; icon: keyof typeof NAV_ICONS; label: string }) {
  const { pathname } = useLocation()
  const on = match.some((m) => pathname === m || (m !== '/' && pathname.startsWith(m + '/')))
  return (
    <Link to={to} aria-current={on ? 'page' : undefined}>
      <NavIcon name={icon} />
      {label}
    </Link>
  )
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)
  // 登録済みの人がアプリを開いたか（登録した直後は「通知を許可する」の手順があるのでバナーを出さない）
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
  // 通知がオフの案内（バナー）は、登録した直後は「通知を許可する」の手順があるので出さない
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
        <p className="muted" style={{ marginTop: 40 }}>
          読み込み中…
        </p>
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
          <p style={{ marginTop: 0 }}>読み込めませんでした。</p>
          <p className="muted">
            通信の状態が悪いか、サーバーが一時的に混んでいます。登録は消えていません。
            少し待ってから、もう一度お試しください。
          </p>
          <button className="primary" onClick={() => void reload()}>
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
      <NotifyBanner show={pushOff} />
      <div className="app">
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/a/:id" element={<AssignmentDetailPage />} />
          <Route path="/a/:id/take" element={<QuizTakePage />} />
          <Route path="/courses" element={<CoursesPage />} />
          <Route path="/timetable" element={<TimetablePage />} />
          <Route path="/syllabus" element={<SyllabusPage />} />
          <Route path="/syllabus/:year/:code" element={<SyllabusDetailPage />} />
          <Route path="/materials" element={<MaterialsPage />} />
          {QuizDemoPage && (
            <Route
              path="/dev/quiz"
              element={
                <Suspense fallback={<p className="muted">読み込み中…</p>}>
                  <QuizDemoPage />
                </Suspense>
              }
            />
          )}
          <Route
            path="/materials/view/:id"
            element={
              <Suspense fallback={<p className="muted">読み込み中…</p>}>
                <PdfViewerPage />
              </Suspense>
            }
          />
          <Route path="/patch-notes" element={<PatchNotesPage />} />
          <Route path="/menu" element={<MenuPage me={me} />} />
          <Route path="/calendar" element={<CalendarPage />} />
          <Route path="/notices" element={<NoticesPage me={me} />} />
          <Route path="/settings" element={<SettingsPage me={me} onChange={setMe} />} />
          <Route
            path="/admin"
            element={me.is_admin ? <AdminPage /> : <Navigate to="/" replace />}
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </div>

      <nav className="bottom">
        <Tab to="/" match={['/', '/a']} icon="tasks" label="課題" />
        <Tab to="/calendar" match={['/calendar', '/timetable']} icon="timetable" label="カレンダー" />
        <Tab to="/courses" match={['/courses', '/syllabus', '/materials']} icon="courses" label="授業" />
        <Tab to="/menu" match={['/menu', '/settings', '/patch-notes', '/admin', '/notices']} icon="menu" label="メニュー" />
      </nav>
    </>
  )
}
