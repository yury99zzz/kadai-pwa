import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { api, type CalendarClass, type CalendarDay, type CalendarEvent, type ClassNotice } from '../api'
import {
  WEEKDAY_LABELS,
  addDays,
  addMonths,
  dayTitle,
  isDate,
  mondayOf,
  monthGrid,
  monthStart,
  timeJst,
  todayJst,
} from '../calendarDates'
import EventForm, { TAG_LABELS, type ExamPreset } from './EventForm'
import Icon from '../Icon'
import { CardTitle, LoadError, Loading, PageHeader } from '../ui'

type View = 'month' | 'week'

const PERIODS = [1, 2, 3, 4, 5, 6]

function statusText(day: CalendarDay): string {
  if (day.status === 'class') return day.label ?? `授業あり${day.quarter ? `（${day.quarter}Q）` : ''}`
  if (day.status === 'no_class') return `授業なし（${day.label ?? '休み'}）`
  return day.weekday >= 5 ? '土日' : '授業期間外'
}

/** 時刻の柱に入れる短い日付（「12/14」と曜日） */
function shortDay(d: string): { date: string; weekday: string } {
  return { date: `${Number(d.slice(5, 7))}/${Number(d.slice(8))}`, weekday: WEEKDAY_LABELS[(new Date(`${d}T00:00:00Z`).getUTCDay() + 6) % 7] }
}

function shortName(name: string): string {
  return name.replace(/\([1-4]Q\)$/, '')
}

// シラバスの試験の目安が出ている授業か（休講でなく、「試験はない」と消されていない）
function hasHint(c: CalendarClass): boolean {
  return !!c.exam_hint && c.status === 'normal' && !c.exam_dismissed
}

function classCls(c: CalendarClass, base: string): string {
  return [base, c.status !== 'normal' ? c.status : '', c.room_changed ? 'changed' : ''].filter(Boolean).join(' ')
}

export default function CalendarPage() {
  const [params, setParams] = useSearchParams()
  const today = todayJst()
  // 開いた時は週表示。日を指した古いリンク（?d= だけ。プッシュ通知など）は、その日の詳細が出る月表示で開く
  const view: View =
    params.get('view') === 'month' || params.get('view') === 'week'
      ? (params.get('view') as View)
      : params.has('d')
        ? 'month'
        : 'week'
  const selected = isDate(params.get('d')) ? (params.get('d') as string) : today

  const range = useMemo(
    () => (view === 'month' ? monthGrid(selected) : { start: mondayOf(selected), end: addDays(mondayOf(selected), 6) }),
    [view, selected],
  )
  // 読み込んだ範囲ごとに持つ。今の範囲の分がない間は「読み込み中」を出す
  // （前の週の分で描くと、まだ分からないだけの日に「締切はありません」と出てしまう）
  const rangeKey = `${range.start}_${range.end}`
  const [loaded, setLoaded] = useState<Record<string, CalendarDay[]>>({})
  const days = loaded[rangeKey] ?? null
  const [error, setError] = useState<string | null>(null)
  // 予定を足した・変えた時に読み直す
  const [version, setVersion] = useState(0)

  useEffect(() => {
    let alive = true
    setError(null)
    api
      .calendar(range.start, range.end)
      .then((d) => {
        if (alive) setLoaded((prev) => ({ ...prev, [`${range.start}_${range.end}`]: d }))
      })
      .catch((e) => alive && setError(e instanceof Error ? e.message : '読み込めませんでした'))
    return () => {
      alive = false
    }
  }, [range.start, range.end, version])

  const byDate = useMemo(() => new Map((days ?? []).map((d) => [d.date, d])), [days])

  // 自分の授業のこれからの休講・補講・教室変更（大学のポータルから）
  const [notices, setNotices] = useState<ClassNotice[] | null>(null)
  const [noticesFailed, setNoticesFailed] = useState(false)
  const loadNotices = useCallback(() => {
    setNoticesFailed(false)
    api
      .classNotices()
      .then(setNotices)
      .catch(() => setNoticesFailed(true))
  }, [])
  useEffect(loadNotices, [loadNotices])

  // 予定を足した・変えた後は、ほかの範囲の分も古くなっているので捨てる（今の範囲は出したまま読み直す）
  function changed() {
    setLoaded((prev) => (prev[rangeKey] ? { [rangeKey]: prev[rangeKey] } : {}))
    setVersion((v) => v + 1)
  }

  function go(next: { view?: View; d?: string }) {
    const p = new URLSearchParams(params)
    const v = next.view ?? view
    p.set('view', v)
    p.set('d', next.d ?? selected)
    setParams(p, { replace: true })
  }

  const month = monthStart(selected)
  const [y, m] = month.split('-').map(Number)
  const title =
    view === 'month'
      ? `${y}年${m}月`
      : `${dayTitle(range.start).replace(/（.）/, '')} 〜 ${dayTitle(range.end).replace(/（.）/, '')}`

  return (
    <>
      <PageHeader title="カレンダー" />

      <div className="seg" role="tablist" aria-label="表示">
        <button role="tab" aria-selected={view === 'month'} className={view === 'month' ? 'on' : ''} onClick={() => go({ view: 'month' })}>
          月
        </button>
        <button role="tab" aria-selected={view === 'week'} className={view === 'week' ? 'on' : ''} onClick={() => go({ view: 'week' })}>
          週（時間割）
        </button>
      </div>

      <div className="cal-nav">
        <button
          aria-label={view === 'month' ? '前の月' : '前の週'}
          onClick={() => go({ d: view === 'month' ? addMonths(selected, -1) : addDays(selected, -7) })}
        >
          <Icon name="chevronLeft" size={20} />
        </button>
        <b>{title}</b>
        <button
          aria-label={view === 'month' ? '次の月' : '次の週'}
          onClick={() => go({ d: view === 'month' ? addMonths(selected, 1) : addDays(selected, 7) })}
        >
          <Icon name="chevronRight" size={20} />
        </button>
        {selected !== today && (
          <button className="cal-today" onClick={() => go({ d: today })}>
            今日
          </button>
        )}
      </div>

      {error && <LoadError message={error} onRetry={() => setVersion((v) => v + 1)} />}
      {noticesFailed && (
        <p className="muted notices-failed" role="alert">
          休講・教室変更の情報を読み込めませんでした。
          <button className="link-btn" onClick={loadNotices}>
            もう一度
          </button>
        </p>
      )}
      {notices && notices.length > 0 && <NoticeList notices={notices} onPick={(d) => go({ d })} />}
      {days === null && !error && <Loading />}

      {days !== null &&
        (view === 'month' ? (
          <MonthGrid
            start={range.start}
            end={range.end}
            month={month.slice(0, 7)}
            byDate={byDate}
            today={today}
            selected={selected}
            onPick={(d) => go({ d })}
          />
        ) : (
          <WeekGrid start={range.start} byDate={byDate} today={today} selected={selected} onPick={(d) => go({ d })} />
        ))}

      {days !== null && view === 'month' && (
        <p className="cal-legend muted">
          <span className="cal-key class" />
          授業あり
          <span className="cal-key no_class" />
          授業なし
          <span className="cal-key off" />
          授業期間外・土日
          <span className="cal-dot" />
          締切
        </p>
      )}

      {days !== null &&
        (view === 'month' ? (
          byDate.get(selected) && (
            <DayDetail key={selected} day={byDate.get(selected)!} onChanged={changed} />
          )
        ) : (
          <WeekList start={range.start} byDate={byDate} onPick={(d) => go({ view: 'month', d })} />
        ))}

      <p className="muted cal-foot">
        授業の有無は大学の授業日程の通りです（祝日でも授業がある日があります）。
        <Link to="/timetable" className="foot-link">
          クォーターごとの時間割
          <Icon name="chevronRight" size={16} />
        </Link>
      </p>
    </>
  )
}

function MonthGrid(props: {
  start: string
  end: string
  month: string
  byDate: Map<string, CalendarDay>
  today: string
  selected: string
  onPick: (d: string) => void
}) {
  const cells: string[] = []
  for (let d = props.start; d <= props.end; d = addDays(d, 1)) cells.push(d)
  return (
    <div className="cal-month" role="grid" aria-label="月のカレンダー">
      {WEEKDAY_LABELS.map((w, i) => (
        <span key={w} className={`cal-wd${i >= 5 ? ' weekend' : ''}`} role="columnheader">
          {w}
        </span>
      ))}
      {cells.map((d) => {
        const day = props.byDate.get(d)
        const pending = day?.deadlines.filter((x) => !x.done).length ?? 0
        const total = day?.deadlines.length ?? 0
        const note = day?.holiday ?? day?.events[0] ?? (day?.status === 'no_class' ? day.label : null)
        const items = day?.items ?? []
        const exam = day?.classes.some(hasHint) ?? false
        const cls = [
          'cal-day',
          day?.status ?? 'off',
          d.slice(0, 7) !== props.month ? 'other' : '',
          d === props.today ? 'today' : '',
          d === props.selected ? 'sel' : '',
        ]
          .filter(Boolean)
          .join(' ')
        return (
          <button
            key={d}
            className={cls}
            role="gridcell"
            aria-selected={d === props.selected}
            aria-label={`${dayTitle(d)} ${day ? statusText(day) : ''}${items.length ? ` 予定${items.length}件` : ''}${total ? ` 締切${total}件` : ''}`}
            onClick={() => props.onPick(d)}
          >
            <span className="cal-num">{Number(d.slice(8))}</span>
            {note && <span className="cal-note">{note}</span>}
            {items.slice(0, 2).map((it) => (
              <span key={it.id} className={`cal-chip ${it.kind}${it.tag === 'cancel' ? ' cancel' : ''}`}>
                {it.title}
              </span>
            ))}
            {items.length > 2 && <span className="cal-note">ほか{items.length - 2}件</span>}
            {exam && items.length === 0 && <span className="cal-chip hint">試験?</span>}
            {total > 0 && <span className={pending ? 'cal-count' : 'cal-count done'}>{total}</span>}
          </button>
        )
      })}
    </div>
  )
}

function timeText(e: CalendarEvent): string {
  if (!e.start_time) return '終日'
  return e.end_time ? `${e.start_time}〜${e.end_time}` : e.start_time
}

function whoText(e: CalendarEvent): string | null {
  if (e.kind === 'course') return `${e.course_name ?? '授業'}・${TAG_LABELS[e.tag ?? 'other']}${e.period_no ? `（${e.period_no}限）` : ''}`
  if (e.kind === 'members') {
    const names = e.members.map((m) => m.display_name)
    return e.mine ? `${names.join('・')}と` : `${e.creator_name}さんから（${['自分', ...names.slice(1)].join('・')}）`
  }
  return null
}

function EventItems(props: { items: CalendarEvent[]; withDate?: boolean; onEdit?: (e: CalendarEvent) => void; onChanged?: () => void }) {
  const [open, setOpen] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  async function leave(e: CalendarEvent) {
    if (!window.confirm(`「${e.title}」から抜けますか？（自分のカレンダーから消えます）`)) return
    setBusy(true)
    try {
      await api.leaveEvent(e.id)
      props.onChanged?.()
    } catch (err) {
      window.alert(err instanceof Error ? err.message : '抜けられませんでした')
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      {props.items.map((e) => {
        const who = whoText(e)
        const isOpen = open === e.id
        const sd = shortDay(e.day)
        return (
          <div key={e.id} className={`ev-item ${e.kind}${e.tag === 'cancel' ? ' cancel' : ''}`}>
            <button className="ev-head" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : e.id)}>
              <span className="cal-when">
                <b>{props.withDate ? sd.date : timeText(e)}</b>
                {props.withDate && (
                  <small>
                    {sd.weekday} {timeText(e)}
                  </small>
                )}
              </span>
              <span className="cal-what">
                <span>{e.title}</span>
                {who && <small>{who}</small>}
                {e.place && (
                  <small>
                    <Icon name="pin" size={16} className="inline-icon" />
                    {e.place}
                  </small>
                )}
              </span>
            </button>
            {isOpen && (
              <div className="ev-body">
                {e.memo && <p className="ev-memo">{e.memo}</p>}
                <div className="ev-actions">
                  {e.mine && props.onEdit && (
                    <button className="small" onClick={() => props.onEdit!(e)}>
                      <Icon name="edit" />
                      変える・消す
                    </button>
                  )}
                  {!e.mine && e.kind === 'members' && (
                    <button className="small" disabled={busy} onClick={() => void leave(e)}>
                      抜ける
                    </button>
                  )}
                  {!e.mine && e.kind !== 'members' && <small className="muted">変えたり消したりできるのは作った人だけです。</small>}
                </div>
              </div>
            )}
          </div>
        )
      })}
    </>
  )
}

function DayDetail({ day, onChanged }: { day: CalendarDay; onChanged: () => void }) {
  const [form, setForm] = useState<'new' | CalendarEvent | ExamPreset | null>(null)
  const formRef = useRef<HTMLDivElement>(null)
  // 下の「試験の目安」から「日を直す」を押した時は、上に開いたフォームまで動かす
  useEffect(() => {
    if (form !== null && form !== 'new' && !('id' in form)) formRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [form])
  const items = day.items ?? []
  function done(changed: boolean) {
    setForm(null)
    if (changed) onChanged()
  }
  return (
    <section className="card cal-detail" aria-live="polite">
      <h2>{dayTitle(day.date)}</h2>
      <p className={`cal-status ${day.status}`}>{statusText(day)}</p>
      {day.holiday && day.status !== 'class' && day.label !== day.holiday && <p className="muted">祝日：{day.holiday}</p>}
      {day.events.length > 0 && <p className="cal-events">{day.events.join('・')}</p>}

      {items.length > 0 && (
        <>
          <p className="section-label">予定</p>
          <EventItems items={items} onEdit={(e) => setForm(e)} onChanged={onChanged} />
        </>
      )}
      {form === null ? (
        <button className="ev-add" onClick={() => setForm('new')}>
          <Icon name="plus" />
          予定を追加
        </button>
      ) : (
        <div ref={formRef} className="ev-form-wrap">
          <EventForm
            day={day.date}
            event={form !== 'new' && 'id' in form ? form : undefined}
            preset={form !== 'new' && !('id' in form) ? form : undefined}
            onDone={done}
          />
        </div>
      )}

      {day.classes.length > 0 && (
        <>
          <p className="section-label">授業</p>
          {day.classes.map((c) => (
            <Link
              className={classCls(c, 'cal-item')}
              key={`${c.period_no}-${c.course_id}-${c.status}`}
              to={c.code && c.year ? `/syllabus/${c.year}/${c.code}` : '/syllabus'}
            >
              <span className="cal-when">
                <b>{c.period_no ? `${c.period_no}限` : '補講'}</b>
                <small>{c.start}</small>
              </span>
              <span className="cal-what">
                <span className="cal-class-name">{shortName(c.name)}</span>
                {c.status === 'cancelled' && <span className="cal-tag cancel">休講</span>}
                {c.status === 'makeup' && <span className="cal-tag makeup">補講</span>}
                {c.room_changed && <span className="cal-tag change">教室変更</span>}
                <small>
                  {c.rooms}
                  {c.lesson && ` ・ 第${c.lesson}回`}
                </small>
                {c.note && c.status !== 'normal' && <small className="cal-class-note">{c.note}</small>}
                {hasHint(c) && <small className="cal-exam-hint">試験の目安（シラバス）：{c.exam_hint}</small>}
              </span>
            </Link>
          ))}
        </>
      )}

      <ExamHints day={day} onFix={(p) => setForm(p)} onChanged={onChanged} />

      <Deadlines day={day} />
      {day.classes.length === 0 && day.deadlines.length === 0 && day.events.length === 0 && items.length === 0 && (
        <p className="muted">予定はありません。</p>
      )}
    </section>
  )
}

type HintGroup = {
  c: CalendarClass
  periods: number[]
  start: string
  end: string
}

// "9:00" → "09:00"（予定の時刻の形）
function hhmm(t: string): string {
  return t.length === 4 ? `0${t}` : t
}

// その日の、シラバスの試験の目安。2限続きなど同じ回のコマは1つにまとめる
function hintGroups(day: CalendarDay): HintGroup[] {
  const out: HintGroup[] = []
  for (const c of day.classes) {
    if (!c.exam_hint || c.status !== 'normal' || c.exam_lesson == null) continue
    const g = out.find((x) => x.c.course_id === c.course_id && x.c.exam_lesson === c.exam_lesson)
    if (g) {
      g.periods.push(c.period_no)
      if (c.end > g.end) g.end = c.end
    } else out.push({ c, periods: [c.period_no], start: c.start, end: c.end })
  }
  return out
}

// 試験の目安を「この日で確定」「日を直す」「目安を消す（試験はない）」。消したものは「元に戻す」
function ExamHints({ day, onFix, onChanged }: { day: CalendarDay; onFix: (p: ExamPreset) => void; onChanged: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const groups = hintGroups(day)
  if (groups.length === 0) return null

  async function run(f: () => Promise<unknown>) {
    setBusy(true)
    setError(null)
    try {
      await f()
      onChanged()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'できませんでした')
    } finally {
      setBusy(false)
    }
  }

  function preset(g: HintGroup): ExamPreset {
    return {
      course_id: g.c.course_id,
      tag: g.c.exam_tag ?? 'midterm',
      start_time: hhmm(g.start),
      end_time: hhmm(g.end),
      exam_lesson: g.c.exam_lesson!,
      place: g.c.rooms,
      hint: g.c.exam_hint!,
    }
  }

  function confirmHint(g: HintGroup) {
    const p = preset(g)
    const what = `${shortName(g.c.name)}の${TAG_LABELS[p.tag]}（${dayTitle(day.date)} ${g.periods.join('・')}限）`
    if (!window.confirm(`${what}で確定しますか？\nこの授業を選んでいる人みんなのカレンダーに出ます。`)) return
    void run(() =>
      api.createEvent({
        kind: 'course',
        title: '',
        day: day.date,
        start_time: p.start_time,
        end_time: p.end_time,
        place: p.place,
        memo: `シラバスの${p.hint}から確定`,
        member_ids: [],
        course_id: p.course_id,
        tag: p.tag,
        period_no: null,
        exam_lesson: p.exam_lesson,
      }),
    )
  }

  function dismiss(g: HintGroup) {
    if (
      !window.confirm(
        `${shortName(g.c.name)}の「${g.c.exam_hint}」の目安を消しますか？\n「試験はない」として、この授業を選んでいる人みんなのカレンダーから消えます。あとで元に戻せます。`,
      )
    )
      return
    void run(() => api.dismissExamHint(g.c.course_id, g.c.exam_lesson!))
  }

  return (
    <>
      <p className="section-label">試験の目安（シラバスの授業計画から）</p>
      {groups.map((g) => (
        <div key={`${g.c.course_id}-${g.c.exam_lesson}`} className={`exam-hint${g.c.exam_dismissed ? ' dismissed' : ''}`}>
          <span className="cal-tag hint">目安</span>
          <span className="exam-hint-text">
            {shortName(g.c.name)} {g.periods.join('・')}限
            <small>{g.c.exam_dismissed ? `${g.c.exam_hint}（試験はないとして消しました）` : g.c.exam_hint}</small>
          </span>
          <div className="exam-hint-actions">
            {g.c.exam_dismissed ? (
              <button
                className="small"
                disabled={busy}
                onClick={() => void run(() => api.restoreExamHint(g.c.course_id, g.c.exam_lesson!))}
              >
                <Icon name="refresh" />
                元に戻す
              </button>
            ) : (
              <>
                <button className="small primary" disabled={busy} onClick={() => confirmHint(g)}>
                  <Icon name="check" />
                  この日で確定
                </button>
                <button className="small" disabled={busy} onClick={() => onFix(preset(g))}>
                  <Icon name="edit" />
                  日を直す
                </button>
                <button className="small" disabled={busy} onClick={() => dismiss(g)}>
                  <Icon name="trash" />
                  目安を消す
                </button>
              </>
            )}
          </div>
        </div>
      ))}
      <p className="muted exam-hint-note">
        確定すると、この授業を選んでいる人みんなのカレンダーに中間・期末テストとして出ます（作った人の名前は出ません）。
      </p>
      {error && <div className="error">{error}</div>}
    </>
  )
}

function Deadlines({ day, withDate }: { day: CalendarDay; withDate?: boolean }) {
  if (day.deadlines.length === 0) return null
  return (
    <>
      <p className="section-label">{withDate ? dayTitle(day.date) : '締切'}</p>
      {day.deadlines.map((a) => (
        <Link className={a.done ? 'cal-item done' : 'cal-item'} key={a.id} to={`/a/${encodeURIComponent(a.id)}`}>
          <span className="cal-when">
            <b>{timeJst(a.due_at)}</b>
            <small>{a.type === 'quiz' ? '小テスト' : '課題'}</small>
          </span>
          <span className="cal-what">
            {a.title}
            <small>
              {shortName(a.course_name)}
              {a.done && ' ・ 提出済み'}
            </small>
          </span>
        </Link>
      ))}
    </>
  )
}

function WeekGrid(props: {
  start: string
  byDate: Map<string, CalendarDay>
  today: string
  selected: string
  onPick: (d: string) => void
}) {
  const weekdays = [0, 1, 2, 3, 4].map((i) => addDays(props.start, i))
  return (
    <div className="week cal-week" role="table" aria-label="週の時間割">
      <div className="week-head" role="row">
        <span />
        {weekdays.map((d, i) => {
          const day = props.byDate.get(d)
          return (
            <span key={d} role="columnheader" className={d === props.today ? 'cal-wk-today' : ''}>
              {WEEKDAY_LABELS[i]}
              <small>{Number(d.slice(5, 7))}/{Number(d.slice(8))}</small>
              {day?.holiday && <small className="cal-wk-hol">{day.holiday}</small>}
            </span>
          )
        })}
      </div>
      {PERIODS.map((p) => (
        <div className="week-row" role="row" key={p}>
          <span className="week-time" role="rowheader">
            <b>{p}</b>
          </span>
          {weekdays.map((d) => {
            const day = props.byDate.get(d)
            const makeups = day?.classes.filter((c) => c.period_no === p && c.status === 'makeup') ?? []
            if (day && day.status !== 'class' && makeups.length === 0) {
              return p === 1 ? (
                <div className={`week-cell cal-closed ${day.status}`} role="cell" key={d}>
                  <span>{day.status === 'no_class' ? day.label ?? '授業なし' : '授業期間外'}</span>
                </div>
              ) : (
                <div className={`week-cell cal-closed ${day.status}`} role="cell" key={d} />
              )
            }
            const classes = day?.classes.filter((c) => c.period_no === p) ?? []
            return (
              <div className="week-cell" role="cell" key={d}>
                {classes.map((c) => (
                  <Link
                    className={classCls(c, c.certain ? 'class' : 'class maybe')}
                    key={`${c.course_id}-${c.status}`}
                    to={c.code && c.year ? `/syllabus/${c.year}/${c.code}` : '/syllabus'}
                  >
                    <span className="class-name">{shortName(c.name)}</span>
                    {c.status === 'cancelled' && <span className="class-badge cancel">休講</span>}
                    {c.status === 'makeup' && <span className="class-badge makeup">補講</span>}
                    <span className="class-room">
                      {c.room_changed && <span className="class-badge">変更</span>}
                      {c.rooms}
                    </span>
                    {c.lesson && c.status === 'normal' && <span className="class-room">第{c.lesson}回</span>}
                    {hasHint(c) && <span className="class-badge hint">試験?</span>}
                  </Link>
                ))}
              </div>
            )
          })}
        </div>
      ))}
    </div>
  )
}

function NoticeList({ notices, onPick }: { notices: ClassNotice[]; onPick: (d: string) => void }) {
  const [all, setAll] = useState(false)
  const shown = all ? notices : notices.slice(0, 3)
  return (
    <section className="card cal-notices" aria-label="休講・補講・教室変更">
      <CardTitle icon="portal">休講・補講・教室変更</CardTitle>
      {shown.map((n) => (
        <button key={`${n.id}-${n.course_id}`} className={`cal-notice ${n.kind}`} onClick={() => n.date_from && onPick(n.date_from)}>
          <span className={`cal-tag ${n.kind === 'cancel' ? 'cancel' : n.kind === 'makeup' ? 'makeup' : 'change'}`}>{n.kind_label}</span>
          <span className="cal-notice-text">
            {shortName(n.course_name)} {n.when}
            <small>
              {n.kind === 'cancel'
                ? n.reason && `理由：${n.reason}`
                : n.new_rooms
                  ? `${n.kind === 'makeup' ? '教室' : '変更後の教室'}：${n.new_rooms}`
                  : n.remark}
            </small>
          </span>
        </button>
      ))}
      {notices.length > 3 && (
        <button className="link-btn" onClick={() => setAll(!all)}>
          {all ? '閉じる' : `ほか${notices.length - 3}件を見る`}
        </button>
      )}
    </section>
  )
}

function WeekList({ start, byDate, onPick }: { start: string; byDate: Map<string, CalendarDay>; onPick: (d: string) => void }) {
  const all = [0, 1, 2, 3, 4, 5, 6].map((i) => byDate.get(addDays(start, i))).filter((d): d is CalendarDay => !!d)
  const withDeadlines = all.filter((d) => d.deadlines.length > 0)
  const withEvents = all.filter((d) => d.events.length > 0 || (d.status === 'class' && d.holiday))
  const items = all.flatMap((d) => d.items ?? [])
  const hints = all.flatMap((d) =>
    d.classes.filter(hasHint).map((c) => ({ day: d.date, c })),
  )
  return (
    <section className="card cal-detail">
      <h2>この週の予定</h2>
      {items.length === 0 ? (
        <p className="muted">予定はありません。予定を足すには、月の表示で日を選んでください。</p>
      ) : (
        <EventItems items={items} withDate />
      )}
      {hints.length > 0 && (
        <>
          <p className="section-label">試験の目安（シラバスの授業計画から）</p>
          {hints.map(({ day, c }) => (
            <button key={`${day}-${c.course_id}-${c.period_no}`} className="cal-notice" onClick={() => onPick(day)}>
              <span className="cal-tag hint">目安</span>
              <span className="cal-notice-text">
                {shortName(c.name)} {dayTitle(day)} {c.period_no}限
                <small>{c.exam_hint}</small>
              </span>
            </button>
          ))}
        </>
      )}
      <h2 className="cal-sub">この週の締切</h2>
      {withDeadlines.length === 0 ? (
        <p className="muted">締切はありません。</p>
      ) : (
        withDeadlines.map((d) => <Deadlines key={d.date} day={d} withDate />)
      )}
      {withEvents.length > 0 && (
        <>
          <p className="section-label">行事・祝日</p>
          {withEvents.map((d) => (
            <p key={d.date} className="cal-events">
              {dayTitle(d.date)}　{[...(d.status === 'class' && d.label ? [d.label] : []), ...d.events].join('・')}
            </p>
          ))}
        </>
      )}
    </section>
  )
}
