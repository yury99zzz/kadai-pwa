import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type Course, type CourseSlot } from './../api'
import Icon from '../Icon'
import { Empty, Loading, PageHeader } from '../ui'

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
      <PageHeader title="授業" />
      <nav className="hub" aria-label="授業の情報">
        <Link to="/syllabus">
          <Icon name="syllabus" size={20} />
          シラバス
          <small>授業を検索して内容・評価方法を見る</small>
        </Link>
        <Link to="/materials">
          <Icon name="materials" size={20} />
          授業資料
          <small>ロック前にコピーした資料・解答表示版</small>
        </Link>
      </nav>
      <h2 className="section">受講しているコース</h2>
      <p className="muted">
        チェックしたコースの課題だけが一覧と通知に出ます。Qが変わると、新しいQのコースに自動でチェックが入ります（外したものはそのまま）。
      </p>

      {error && <div className="error">{error}</div>}
      {saved && <div className="notice">保存しました。</div>}

      {courses === null ? (
        <Loading />
      ) : courses.length === 0 ? (
        <Empty icon="courses">まだコースを取得できていません。少し待ってから開き直してください。</Empty>
      ) : (
        <>
          <CourseGroup
            label="今のQ"
            courses={courses.filter((c) => c.is_current)}
            onToggle={toggle}
          />
          <CourseGroup
            label="そのほか"
            courses={courses.filter((c) => !c.is_current && !c.is_past)}
            onToggle={toggle}
          />
          {courses.some((c) => c.is_past) && (
            <details className="fold">
              <summary>終わったQ・前年度のコース（{courses.filter((c) => c.is_past).length}件）</summary>
              <CourseGroup courses={courses.filter((c) => c.is_past)} onToggle={toggle} />
            </details>
          )}
        </>
      )}

      <div className="btn-row">
        <button className="primary" onClick={() => void save()} disabled={busy || !courses}>
          <Icon name="check" />
          {busy ? '保存中…' : '保存する'}
        </button>
      </div>
    </>
  )
}

function CourseGroup({
  label,
  courses,
  onToggle,
}: {
  label?: string
  courses: Course[]
  onToggle: (id: number) => void
}) {
  if (courses.length === 0) return null
  return (
    <>
      <div className="card">
        {label && <p className="section-label">{label}</p>}
        {courses.map((c) => (
          <div className="row" key={c.id}>
            <input
              id={`course-${c.id}`}
              type="checkbox"
              checked={c.selected}
              onChange={() => onToggle(c.id)}
            />
            <label htmlFor={`course-${c.id}`}>
              {c.name}
              {c.term_label && <span className="muted"> （{c.term_label}）</span>}
              <ClassroomLines slots={c.timetable} />
              {c.syllabus_code && c.syllabus_year && (
                <Link className="syllabus-link" to={`/syllabus/${c.syllabus_year}/${c.syllabus_code}`}>
                  シラバス
                </Link>
              )}
            </label>
          </div>
        ))}
      </div>
    </>
  )
}

/** 同じ教室のコマを「月3・月4・木3：39号館302」の形でまとめる。複数の候補・未定は注意書きをつける。 */
export function groupSlots(slots: CourseSlot[]): { slots: string[]; rooms: string; certain: boolean }[] {
  const groups = new Map<string, { slots: string[]; rooms: string; certain: boolean }>()
  for (const s of slots) {
    const key = `${s.rooms}|${s.certain}`
    const g = groups.get(key) ?? { slots: [], rooms: s.rooms, certain: s.certain }
    if (!g.slots.includes(s.slot)) g.slots.push(s.slot)
    groups.set(key, g)
  }
  return [...groups.values()]
}

function ClassroomLines({ slots }: { slots: CourseSlot[] }) {
  if (slots.length === 0) return null
  return (
    <span className="classroom muted">
      {groupSlots(slots).map((g) => (
        <span key={`${g.rooms}|${g.certain}`} className="classroom-line">
          {g.slots.join('・')}：{g.rooms}
          {!g.certain && g.rooms.includes('または') && '（班などで分かれます）'}
        </span>
      ))}
    </span>
  )
}
