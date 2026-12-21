import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type Course, type CourseSlot } from './../api'
import { Empty, LoadError, Loading, PageHeader } from '../ui'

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
        チェックしたコースの課題だけが一覧と通知に出ます（押すとすぐ保存されます）。Qが変わると、新しいQのコースに自動でチェックが入ります（外したものはそのまま）。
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
