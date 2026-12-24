import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'

import { api, type SyllabusDetail, type SyllabusFilters, type SyllabusItem } from './../api'
import Icon from '../Icon'
import { Empty, LoadError, Loading, PageHeader, useBack } from '../ui'

const PAGE = 20
const WEEKDAYS = ['月', '火', '水', '木', '金']

/** 抜粋の【】で囲まれた部分を強調する（HTML としては扱わず、文字列を分けて描く）。 */
export function splitSnippet(snippet: string): { text: string; hit: boolean }[] {
  const out: { text: string; hit: boolean }[] = []
  const re = /【([^】]*)】/g
  let last = 0
  for (const m of snippet.matchAll(re)) {
    if (m.index! > last) out.push({ text: snippet.slice(last, m.index), hit: false })
    out.push({ text: m[1], hit: true })
    last = m.index! + m[0].length
  }
  if (last < snippet.length) out.push({ text: snippet.slice(last), hit: false })
  return out
}

/** 「第２クォーター 火曜日 １時限 / 第２クォーター 金曜日 ２時限」→「2Q 火1・金2」。読めなければ原文のまま。 */
export function compactSlots(slotsText: string, termText: string): string {
  const t = (slotsText || '').normalize('NFKC')
  const byQ = new Map<string, string[]>()
  for (const m of t.matchAll(/第(\d)クォーター\s*([月火水木金土日])曜日\s*(\d)時限/g)) {
    const list = byQ.get(m[1]) ?? []
    const slot = `${m[2]}${m[3]}`
    if (!list.includes(slot)) list.push(slot)
    byQ.set(m[1], list)
  }
  if (byQ.size > 0) return [...byQ.entries()].map(([q, l]) => `${q}Q ${l.join('・')}`).join(' ／ ')
  const half = t.match(/(前学期|後学期|前期|後期|通年)[^月火水木金土日]*([月火水木金土日])曜日\s*(\d)時限/)
  if (half) return `${half[1]} ${half[2]}${half[3]}`
  return slotsText || termText
}

/** 「生産工学部 土木工学科」→「土木工学科」（学部名は全員同じなので省く）。 */
export function shortDept(dept: string): string {
  return dept.replace(/^生産工学部\s*/, '')
}

export default function SyllabusPage() {
  const [params, setParams] = useSearchParams()
  const q = params.get('q') ?? ''
  const quarter = params.get('quarter') ?? ''
  const weekday = params.get('weekday') ?? ''
  const period = params.get('period') ?? ''
  const grade = params.get('grade') ?? ''
  const dept = params.get('dept') ?? ''

  const [text, setText] = useState(q)
  const [filters, setFilters] = useState<SyllabusFilters | null>(null)
  const [items, setItems] = useState<SyllabusItem[]>([])
  const [total, setTotal] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const seq = useRef(0)

  useEffect(() => {
    api.syllabusFilters().then(setFilters).catch(() => undefined)
  }, [])

  const run = useCallback(
    async (offset: number) => {
      const my = ++seq.current
      setLoading(true)
      setError(null)
      try {
        const r = await api.syllabusSearch({
          q,
          quarter: quarter ? Number(quarter) : undefined,
          weekday,
          period: period ? Number(period) : undefined,
          grade,
          dept,
          offset,
        })
        if (my !== seq.current) return
        setTotal(r.total)
        setItems((prev) => (offset === 0 ? r.items : [...prev, ...r.items]))
      } catch (e) {
        if (my === seq.current) setError(e instanceof Error ? e.message : '検索できませんでした')
      } finally {
        if (my === seq.current) setLoading(false)
      }
    },
    [q, quarter, weekday, period, grade, dept],
  )

  useEffect(() => {
    void run(0)
  }, [run])

  function setParam(key: string, value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next, { replace: true })
  }

  function submit(e: React.FormEvent) {
    e.preventDefault()
    setParam('q', text.trim())
  }

  const anyFilter = quarter || weekday || period || grade || dept

  return (
    <>
      <PageHeader title="シラバス検索" back={{ to: '/materials', label: '授業' }} />
      <form onSubmit={submit} className="search-box">
        <input
          type="search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="科目・教員・内容"
          aria-label="検索語"
        />
        <button className="primary" type="submit">
          <Icon name="syllabus" />
          検索
        </button>
      </form>

      <div className="filters">
        <select value={quarter} onChange={(e) => setParam('quarter', e.target.value)} aria-label="クォーター">
          <option value="">Q すべて</option>
          {[1, 2, 3, 4].map((n) => (
            <option key={n} value={n}>
              {n}Q
            </option>
          ))}
        </select>
        <select value={weekday} onChange={(e) => setParam('weekday', e.target.value)} aria-label="曜日">
          <option value="">曜日 すべて</option>
          {WEEKDAYS.map((d) => (
            <option key={d} value={d}>
              {d}曜
            </option>
          ))}
        </select>
        <select value={period} onChange={(e) => setParam('period', e.target.value)} aria-label="時限">
          <option value="">時限 すべて</option>
          {[1, 2, 3, 4, 5, 6].map((n) => (
            <option key={n} value={n}>
              {n}限
            </option>
          ))}
        </select>
        <select value={grade} onChange={(e) => setParam('grade', e.target.value)} aria-label="学年">
          <option value="">学年 すべて</option>
          {(filters?.grades ?? []).map((g) => (
            <option key={g} value={g}>
              {g}
            </option>
          ))}
        </select>
        <select value={dept} onChange={(e) => setParam('dept', e.target.value)} aria-label="学部・学科">
          <option value="">学科 すべて</option>
          {(filters?.depts ?? []).map((d) => (
            <option key={d} value={d}>
              {d}
            </option>
          ))}
        </select>
        {anyFilter && (
          <button
            type="button"
            onClick={() => {
              const next = new URLSearchParams()
              if (q) next.set('q', q)
              setParams(next, { replace: true })
            }}
          >
            絞り込みを解除
          </button>
        )}
      </div>

      {error && <LoadError message={error} onRetry={() => void run(0)} />}
      {filters && filters.count === 0 && <Empty icon="syllabus">シラバスはまだ取り込まれていません。</Empty>}
      {total !== null && filters && filters.count > 0 && (
        <p className="muted">
          {total}件{total > items.length && `（${items.length}件を表示）`}
        </p>
      )}

      {total === 0 && !loading && filters?.count !== 0 && (
        <Empty icon="syllabus">条件に合うシラバスがありません。言葉や絞り込みを変えてください。</Empty>
      )}
      {items.length > 0 && (
        <div className="card syllabus-list">
          {items.map((it) => (
            <Link key={`${it.year}-${it.code}`} className="syllabus-item" to={`/syllabus/${it.year}/${it.code}`}>
              <span className="syllabus-name">{it.name}</span>
              <span className="muted">{it.teachers || '担当者未定'}</span>
              <span className="muted">
                {[shortDept(it.dept), it.grade].filter(Boolean).join(' ／ ')}
              </span>
              <span className="muted">{compactSlots(it.slots_text, it.term_text)}</span>
            </Link>
          ))}
        </div>
      )}

      {total !== null && total > items.length && (
        <div className="btn-row">
          <button onClick={() => void run(items.length)} disabled={loading}>
            {loading ? '読み込み中…' : `さらに${Math.min(PAGE, total - items.length)}件表示`}
          </button>
        </div>
      )}
      {loading && items.length === 0 && <Loading />}
    </>
  )
}

export function SyllabusDetailPage() {
  const { year, code } = useParams()
  const [d, setD] = useState<SyllabusDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const back = useBack('/syllabus')

  useEffect(() => {
    if (!year || !code) return
    setD(null)
    setError(null)
    api
      .syllabusDetail(year, code)
      .then(setD)
      .catch((e) => setError(e instanceof Error ? e.message : '読み込めませんでした'))
  }, [year, code, attempt])

  const header = (title: string) => <PageHeader title={title} back={{ label: '戻る', onClick: back }} />
  if (error)
    return (
      <>
        {header('シラバス')}
        <LoadError message={error} onRetry={() => setAttempt((n) => n + 1)} />
      </>
    )
  if (!d)
    return (
      <>
        {header('シラバス')}
        <Loading />
      </>
    )

  const Section = ({ title, body }: { title: string; body: string }) =>
    body ? (
      <>
        <h2 className="section">{title}</h2>
        <div className="card prose">{body}</div>
      </>
    ) : null

  return (
    <>
      {header(d.name)}
      {d.name_en && <p className="muted name-en">{d.name_en}</p>}
      <div className="card">
        <Row label="開講年度" value={`${d.year}年度`} />
        <Row label="授業コード" value={d.code} />
        <Row label="学期" value={d.term_text} />
        <Row label="時間割" value={d.slots_text} />
        {d.classrooms.length > 0 && (
          <Row
            label="教室"
            value={d.classrooms
              .filter((c, i, a) => a.findIndex((x) => x.rooms === c.rooms && x.slot === c.slot) === i)
              .map((c) => `${c.slot}：${c.rooms}`)
              .join('\n')}
          />
        )}
        <Row label="担当者" value={d.teachers} />
        <Row label="学部・学科等" value={d.dept} />
        <Row label="学年" value={d.grade} />
        <Row label="単位数" value={d.credits} />
      </div>
      <Section title="授業の目的と概要" body={d.purpose} />
      <Section title="授業科目の教育課程内の位置づけと水準" body={d.position} />
      <Section title="到達目標" body={d.goals} />
      <Section title="成績評価方法" body={d.grading} />
      <Section title="履修上の注意・学修上の助言" body={d.notes} />
      {d.plan.length > 0 && (
        <>
          <h2 className="section">授業計画</h2>
          <div className="card">
            {d.plan.map((p, i) => (
              <div className="row plan-row" key={i}>
                <b>{p.no}</b>
                {p.teacher && <span className="muted"> {p.teacher}</span>}
                <div className="prose">{p.body}</div>
              </div>
            ))}
          </div>
        </>
      )}
      <Books title="教科書" books={d.textbooks} />
      <Books title="参考書" books={d.references} />
      <Section title="教員連絡先" body={d.contact} />
      {Object.entries(d.extra).map(([k, v]) => (
        <Section key={k} title={k} body={v} />
      ))}
    </>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  if (!value) return null
  // 長い値（時間割・担当者）は、見出しの下に回す。横に並べると見出しが 1 文字ずつ縦に割れる
  return (
    <div className={value.split('\n').some((v) => v.length > 24) ? 'row stack' : 'row'}>
      <label>{label}</label>
      <span className="lines">{value}</span>
    </div>
  )
}

function Books({ title, books }: { title: string; books: Record<string, string>[] }) {
  if (books.length === 0) return null
  return (
    <>
      <h2 className="section">{title}</h2>
      <div className="card">
        {books.map((b, i) => (
          <div className="row" key={i}>
            <span>
              {b['タイトル'] || Object.values(b).filter(Boolean).join(' / ')}
              <span className="muted">
                {' '}
                {[b['著者名'], b['出版社'], b['ISBN']].filter(Boolean).join(' ／ ')}
              </span>
            </span>
          </div>
        ))}
      </div>
    </>
  )
}
