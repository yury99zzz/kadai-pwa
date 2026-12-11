import { useEffect, useState } from 'react'

import { api, type CalendarEvent, type Course, type EventInput, type EventKind, type EventTag, type Person } from '../api'
import Icon from '../Icon'
import { CardTitle, Loading } from '../ui'

const KINDS: [EventKind, string][] = [
  ['personal', '自分だけ'],
  ['members', 'メンバーと'],
  ['course', '授業の予定'],
]

export const TAG_LABELS: Record<EventTag, string> = {
  midterm: '中間テスト',
  final: '期末テスト',
  cancel: '休講',
  other: 'その他',
}

// シラバスの試験の目安から「日を直す」時に、最初から入れておく値
export type ExamPreset = {
  course_id: number
  tag: 'midterm' | 'final'
  start_time: string
  end_time: string
  exam_lesson: number
  // 教室
  place: string
  // 「第7回 授業内試験」
  hint: string
}

// カレンダーの予定を作る・変えるフォーム（spec「カレンダー」第2段階）
export default function EventForm(props: {
  day: string
  event?: CalendarEvent
  preset?: ExamPreset
  onDone: (changed: boolean) => void
}) {
  const ev = props.event
  const pre = props.preset
  const [kind, setKind] = useState<EventKind>(ev?.kind ?? (pre ? 'course' : 'personal'))
  const [title, setTitle] = useState(ev?.title ?? '')
  const [day, setDay] = useState(ev?.day ?? props.day)
  const [allDay, setAllDay] = useState(ev ? ev.start_time === null : !pre)
  const [start, setStart] = useState(ev?.start_time ?? pre?.start_time ?? '10:00')
  const [end, setEnd] = useState(ev?.end_time ?? pre?.end_time ?? '')
  const [place, setPlace] = useState(ev?.place ?? pre?.place ?? '')
  const [memo, setMemo] = useState(ev?.memo ?? '')
  const [memberIds, setMemberIds] = useState<number[]>(ev?.members.map((m) => m.id) ?? [])
  const [courseId, setCourseId] = useState<number | null>(ev?.course_id ?? pre?.course_id ?? null)
  const [tag, setTag] = useState<EventTag>(ev?.tag ?? pre?.tag ?? 'midterm')
  const examLesson = ev?.exam_lesson ?? pre?.exam_lesson ?? null
  const [period, setPeriod] = useState<number | null>(ev?.period_no ?? null)
  const [people, setPeople] = useState<Person[] | null>(null)
  const [courses, setCourses] = useState<Course[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (kind === 'members' && people === null) api.calendarPeople().then(setPeople).catch(() => setPeople([]))
    if (kind === 'course' && courses === null)
      api
        .courses()
        .then((cs) => {
          const mine = cs.filter((c) => c.selected).sort((a, b) => Number(b.is_current) - Number(a.is_current))
          setCourses(mine)
          if (courseId === null && mine.length > 0) setCourseId(mine[0].id)
        })
        .catch(() => setCourses([]))
  }, [kind, people, courses, courseId])

  async function save() {
    const body: EventInput = {
      kind,
      title: title.trim(),
      day,
      start_time: allDay ? null : start || null,
      end_time: allDay || !end ? null : end,
      place: place.trim(),
      memo: memo.trim(),
      member_ids: kind === 'members' ? memberIds : [],
      course_id: kind === 'course' ? courseId : null,
      tag: kind === 'course' ? tag : null,
      period_no: kind === 'course' && tag === 'cancel' ? period : null,
      exam_lesson: kind === 'course' && (tag === 'midterm' || tag === 'final') ? examLesson : null,
    }
    setBusy(true)
    setError(null)
    try {
      if (ev) await api.updateEvent(ev.id, body)
      else await api.createEvent(body)
      props.onDone(true)
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存できませんでした')
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (!ev || !window.confirm(`「${ev.title}」を消しますか？${ev.kind !== 'personal' ? '（ほかの人のカレンダーからも消えます）' : ''}`)) return
    setBusy(true)
    try {
      await api.deleteEvent(ev.id)
      props.onDone(true)
    } catch (e) {
      setError(e instanceof Error ? e.message : '消せませんでした')
      setBusy(false)
    }
  }

  function toggleMember(id: number) {
    setMemberIds((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]))
  }

  return (
    <form
      className="ev-form"
      onSubmit={(e) => {
        e.preventDefault()
        void save()
      }}
    >
      <CardTitle icon={ev || pre ? 'edit' : 'plus'}>{ev ? '予定を変える' : pre ? '試験の日を直す' : '予定を追加'}</CardTitle>
      {pre && <p className="muted ev-hint">シラバスの目安：{pre.hint}。正しい日・時刻にして保存すると、目安の代わりにこの予定が出ます。</p>}
      {!ev && !pre && (
        <div className="seg" role="group" aria-label="予定の種類">
          {KINDS.map(([k, label]) => (
            <button type="button" key={k} className={kind === k ? 'on' : ''} aria-pressed={kind === k} onClick={() => setKind(k)}>
              {label}
            </button>
          ))}
        </div>
      )}

      {kind === 'course' && (
        <>
          <label className="ev-field">
            <span>授業</span>
            {courses === null ? (
              <span className="muted">読み込み中…</span>
            ) : courses.length === 0 ? (
              <span className="muted">コースを選んでいません。「授業」でコースを選んでください。</span>
            ) : (
              <select value={courseId ?? ''} onChange={(e) => setCourseId(Number(e.target.value))}>
                {courses.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            )}
          </label>
          <div className="seg ev-tags" role="group" aria-label="授業の予定の種類">
            {(Object.keys(TAG_LABELS) as EventTag[]).map((t) => (
              <button type="button" key={t} className={tag === t ? 'on' : ''} aria-pressed={tag === t} onClick={() => setTag(t)}>
                {TAG_LABELS[t]}
              </button>
            ))}
          </div>
          {tag === 'cancel' && (
            <label className="ev-field">
              <span>時限</span>
              <select value={period ?? ''} onChange={(e) => setPeriod(e.target.value ? Number(e.target.value) : null)}>
                <option value="">その日のこの授業すべて</option>
                {[1, 2, 3, 4, 5, 6, 7].map((p) => (
                  <option key={p} value={p}>
                    {p}限
                  </option>
                ))}
              </select>
            </label>
          )}
          <p className="muted ev-hint">この授業を選んでいる人みんなのカレンダーに出ます（作った人の名前は出ません）。</p>
        </>
      )}

      <label className="ev-field">
        <span>タイトル</span>
        <input
          value={title}
          maxLength={60}
          placeholder={kind === 'course' ? TAG_LABELS[tag] : '例：歯医者、勉強会'}
          onChange={(e) => setTitle(e.target.value)}
        />
      </label>
      <label className="ev-field">
        <span>日付</span>
        <input type="date" value={day} required onChange={(e) => setDay(e.target.value)} />
      </label>
      <label className="row ev-check">
        <input type="checkbox" checked={allDay} onChange={(e) => setAllDay(e.target.checked)} />
        終日
      </label>
      {!allDay && (
        <div className="ev-times">
          <input type="time" aria-label="始まり" value={start} required onChange={(e) => setStart(e.target.value)} />
          〜
          <input type="time" aria-label="終わり" value={end} onChange={(e) => setEnd(e.target.value)} />
        </div>
      )}
      <label className="ev-field">
        <span>場所</span>
        <input value={place} maxLength={60} onChange={(e) => setPlace(e.target.value)} />
      </label>
      <label className="ev-field">
        <span>メモ</span>
        <textarea value={memo} maxLength={2000} rows={2} onChange={(e) => setMemo(e.target.value)} />
      </label>

      {kind === 'members' && (
        <fieldset className="ev-members">
          <legend>メンバー（選んだ人のカレンダーにも入ります）</legend>
          {people === null ? (
            <Loading />
          ) : people.length === 0 ? (
            <p className="muted">ほかのメンバーがいません。</p>
          ) : (
            people.map((p) => (
              <label className="row" key={p.id}>
                <input type="checkbox" checked={memberIds.includes(p.id)} onChange={() => toggleMember(p.id)} />
                {p.display_name}
              </label>
            ))
          )}
        </fieldset>
      )}

      {error && <div className="error">{error}</div>}
      <div className="ev-actions">
        <button type="submit" className="primary" disabled={busy}>
          <Icon name="check" />
          {ev ? '保存する' : '追加する'}
        </button>
        <button type="button" disabled={busy} onClick={() => props.onDone(false)}>
          やめる
        </button>
        {ev && (
          <button type="button" className="danger" disabled={busy} onClick={() => void remove()}>
            <Icon name="trash" />
            消す
          </button>
        )}
      </div>
    </form>
  )
}
