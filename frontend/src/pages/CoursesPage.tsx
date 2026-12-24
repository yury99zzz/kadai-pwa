import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type Course } from './../api'
import ClassroomLines from '../ClassroomLines'
import { Empty, LoadError, Loading, PageHeader, SwitchRow } from '../ui'

export default function CoursesPage() {
  const [courses, setCourses] = useState<Course[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [state, setState] = useState<'idle' | 'saving' | 'saved' | 'failed'>('idle')
  // 続けて押しても、最後の状態が必ず残るように1つずつ順に送る
  const wanted = useRef<number[] | null>(null)
  const sending = useRef(false)

  const load = useCallback(() => {
    setError(null)
    api
      .courses()
      // 選んでいるものを上に。並べるのは開いた時だけ（押すたびに動くと、次に押す場所がずれる）
      .then((cs) => setCourses([...cs].sort((a, b) => Number(b.selected) - Number(a.selected))))
      .catch((e) => setError(e instanceof Error ? e.message : '読み込めませんでした'))
  }, [])
  useEffect(load, [load])

  async function flush() {
    if (sending.current) return
    sending.current = true
    setState('saving')
    try {
      while (wanted.current) {
        const ids = wanted.current
        wanted.current = null
        try {
          await api.putMyCourses(ids)
        } catch (e) {
          wanted.current ??= ids
          throw e
        }
      }
      setState('saved')
    } catch {
      setState('failed')
    } finally {
      sending.current = false
    }
  }

  function toggle(id: number) {
    if (!courses) return
    const next = courses.map((c) => (c.id === id ? { ...c, selected: !c.selected } : c))
    setCourses(next)
    wanted.current = next.filter((c) => c.selected).map((c) => c.id)
    void flush()
  }

  return (
    <>
      <PageHeader
        title="受講するコース"
        back={{ to: '/materials', label: '授業' }}
        action={
          <span className="muted" role="status">
            {state === 'saving' ? '保存中…' : state === 'saved' ? '保存しました' : ''}
          </span>
        }
      />
      <p className="muted">
        オンのコースの課題だけが、一覧と通知に出ます。Qが変わると、新しいQのコースは自動でオンになります。
      </p>
      {state === 'failed' && <LoadError message="保存できませんでした。" retryLabel="もう一度保存する" onRetry={() => void flush()} />}

      {error ? (
        <LoadError message={error} onRetry={load} />
      ) : courses === null ? (
        <Loading />
      ) : courses.length === 0 ? (
        <Empty icon="courses">まだコースを取得できていません。少し待ってから開き直してください。</Empty>
      ) : (
        <>
          <CourseGroup label="今のQ" courses={courses.filter((c) => c.is_current)} onToggle={toggle} />
          <CourseGroup label="そのほか" courses={courses.filter((c) => !c.is_current && !c.is_past)} onToggle={toggle} />
          {courses.some((c) => c.is_past) && (
            <details className="fold">
              <summary>終わったQ・前年度のコース（{courses.filter((c) => c.is_past).length}件）</summary>
              <CourseGroup courses={courses.filter((c) => c.is_past)} onToggle={toggle} />
            </details>
          )}
        </>
      )}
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
    <section>
      {label && <h2 className="section">{label}</h2>}
      <div className="card switches">
        {courses.map((c) => (
          <SwitchRow
            key={c.id}
            id={`course-${c.id}`}
            label={c.name}
            note={c.timetable.length > 0 ? <ClassroomLines slots={c.timetable} /> : c.term_label}
            checked={c.selected}
            onChange={() => onToggle(c.id)}
          >
            {c.syllabus_code && c.syllabus_year && (
              <Link className="syllabus-link" aria-label={`${c.name}のシラバス`} to={`/syllabus/${c.syllabus_year}/${c.syllabus_code}`}>
                シラバス
              </Link>
            )}
          </SwitchRow>
        ))}
      </div>
    </section>
  )
}
