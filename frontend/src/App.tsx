import { useCallback, useEffect, useState } from 'react'
import { NavLink, Navigate, Route, Routes } from 'react-router-dom'

import { ApiError, api, type Me } from './api'
import { refreshPushSubscription } from './push'
import AdminPage from './pages/AdminPage'
import AssignmentDetailPage from './pages/AssignmentDetailPage'
import CoursesPage from './pages/CoursesPage'
import MaterialsPage from './pages/MaterialsPage'
import HomePage from './pages/HomePage'
import RegisterPage from './pages/RegisterPage'
import SettingsPage from './pages/SettingsPage'

export default function App() {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)

  const reload = useCallback(async () => {
    try {
      setMe(await api.me())
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setMe(null)
      else throw e
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void reload()
  }, [reload])

  // アプリを開いた時に通知の送り先を確認し、サーバー側で消えていたら登録し直す
  useEffect(() => {
    if (me) void refreshPushSubscription()
  }, [me])

  if (loading) {
    return (
      <div className="app">
        <p className="muted" style={{ marginTop: 40 }}>
          読み込み中…
        </p>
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
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/a/:id" element={<AssignmentDetailPage />} />
          <Route path="/courses" element={<CoursesPage />} />
          <Route path="/materials" element={<MaterialsPage />} />
          <Route path="/settings" element={<SettingsPage me={me} onChange={setMe} />} />
          <Route
            path="/admin"
            element={me.is_admin ? <AdminPage /> : <Navigate to="/" replace />}
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </div>

      <nav className="bottom">
        <NavLink to="/" end>
          <span className="icon">📋</span>
          課題
        </NavLink>
        <NavLink to="/courses">
          <span className="icon">🎓</span>
          コース
        </NavLink>
        <NavLink to="/materials">
          <span className="icon">📄</span>
          資料
        </NavLink>
        <NavLink to="/settings">
          <span className="icon">⚙️</span>
          設定
        </NavLink>
        {me.is_admin && (
          <NavLink to="/admin">
            <span className="icon">🛠</span>
            管理
          </NavLink>
        )}
      </nav>
    </>
  )
}
