import { useEffect, useState } from 'react'

import { api, type Course } from './../api'

export default function CoursesPage() {
  const [courses, setCourses] = useState<Course[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api
      .courses()
      .then(setCourses)
      .catch((e) => setError(e instanceof Error ? e.message : '読み込めませんでした'))
  }, [])

  function toggle(id: number) {
    setCourses((prev) =>
      prev?.map((c) => (c.id === id ? { ...c, selected: !c.selected } : c)) ?? null,
    )
    setSaved(false)
  }

  async function save() {
    if (!courses) return
    setBusy(true)
    setError(null)
    try {
      setCourses(await api.putMyCourses(courses.filter((c) => c.selected).map((c) => c.id)))
      setSaved(true)
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存できませんでした')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <header className="top">
        <h1>受講しているコース</h1>
      </header>
      <p className="muted">チェックしたコースの課題だけが一覧と通知に出ます。</p>

      {error && <div className="error">{error}</div>}
      {saved && <div className="notice">保存しました。</div>}

      {courses === null ? (
        <p className="muted">読み込み中…</p>
      ) : courses.length === 0 ? (
        <div className="card">まだコースを取得できていません。少し待ってから開き直してください。</div>
      ) : (
        <div className="card">
          {courses.map((c) => (
            <div className="row" key={c.id}>
              <input
                id={`course-${c.id}`}
                type="checkbox"
                checked={c.selected}
                onChange={() => toggle(c.id)}
              />
              <label htmlFor={`course-${c.id}`}>{c.name}</label>
            </div>
          ))}
        </div>
      )}

      <div className="btn-row">
        <button className="primary" onClick={() => void save()} disabled={busy || !courses}>
          {busy ? '保存中…' : '保存する'}
        </button>
      </div>
    </>
  )
}
