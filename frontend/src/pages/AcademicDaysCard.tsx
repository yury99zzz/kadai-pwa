import { useEffect, useState } from 'react'

import { api, type AcademicDay } from '../api'

const KIND_LABELS: Record<AcademicDay['kind'], string> = {
  no_class: '授業なし',
  class: '授業あり（祝日でも）',
  event: '行事',
}
const WEEKDAYS = ['月', '火', '水', '木', '金']

// 運用者：大学の授業日程の「授業がない日・祝日だけど授業がある日・行事」を入れる（カレンダーに出る）
export default function AcademicDaysCard({ onError }: { onError: (m: string) => void }) {
  const [days, setDays] = useState<AcademicDay[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState({ start: '', end: '', kind: 'no_class' as AcademicDay['kind'], title: '', swap: '' })

  useEffect(() => {
    api
      .adminAcademicDays()
      .then(setDays)
      .catch((e) => onError(e instanceof Error ? e.message : '読み込めませんでした'))
  }, [onError])

  async function add() {
    setBusy(true)
    try {
      await api.addAcademicDay({
        start_date: form.start,
        end_date: form.end || null,
        kind: form.kind,
        title: form.title,
        as_weekday: form.kind === 'class' && form.swap !== '' ? Number(form.swap) : null,
      })
      setDays(await api.adminAcademicDays())
      setForm((f) => ({ ...f, start: '', end: '', title: '', swap: '' }))
    } catch (e) {
      onError(e instanceof Error ? e.message : '保存できませんでした')
    } finally {
      setBusy(false)
    }
  }

  async function remove(d: AcademicDay) {
    if (!window.confirm(`「${d.title}」（${d.start_date}）を消しますか？`)) return
    try {
      await api.deleteAcademicDay(d.id)
      setDays((prev) => prev?.filter((x) => x.id !== d.id) ?? null)
    } catch (e) {
      onError(e instanceof Error ? e.message : '消せませんでした')
    }
  }

  return (
    <div className="card">
      <p className="section-label" style={{ marginTop: 0 }}>
        授業がない日・祝日の授業・行事（カレンダーに出ます）
      </p>
      <p className="muted" style={{ marginTop: 0 }}>
        祝日は自動で「授業なし」になります。祝日でも授業がある日は「授業あり」で入れてください。別の曜日の授業をする日（振替）は、授業ありで曜日を選びます。
      </p>
      <label className="field">
        <span>種類</span>
        <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value as AcademicDay['kind'] })}>
          {Object.entries(KIND_LABELS).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
      <div style={{ display: 'flex', gap: 8 }}>
        <label className="field" style={{ flex: 1 }}>
          <span>日付</span>
          <input type="date" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} />
        </label>
        <label className="field" style={{ flex: 1 }}>
          <span>終わり（期間の時）</span>
          <input type="date" value={form.end} onChange={(e) => setForm({ ...form, end: e.target.value })} />
        </label>
      </div>
      <label className="field">
        <span>名前（例：冬休み・スポーツの日・桜泉祭）</span>
        <input value={form.title} maxLength={60} onChange={(e) => setForm({ ...form, title: e.target.value })} />
      </label>
      {form.kind === 'class' && (
        <label className="field">
          <span>振替（別の曜日の授業をする時だけ）</span>
          <select value={form.swap} onChange={(e) => setForm({ ...form, swap: e.target.value })}>
            <option value="">なし（その日の曜日の授業）</option>
            {WEEKDAYS.map((w, i) => (
              <option key={w} value={i}>
                {w}曜日の授業をする
              </option>
            ))}
          </select>
        </label>
      )}
      <button className="primary" disabled={busy || !form.start || !form.title.trim()} onClick={() => void add()}>
        追加する
      </button>

      {days === null ? (
        <p className="muted">読み込み中…</p>
      ) : (
        days.map((d) => (
          <div className="row" key={d.id}>
            <span>
              {d.start_date}
              {d.end_date !== d.start_date && `〜${d.end_date}`} {d.title}
              <span className="muted">
                {' '}
                （{KIND_LABELS[d.kind]}
                {d.as_weekday !== null && `・${WEEKDAYS[d.as_weekday]}曜日の授業`}）
              </span>
            </span>
            <button className="danger" style={{ flex: "none", padding: "4px 10px" }} onClick={() => void remove(d)}>
              消す
            </button>
          </div>
        ))
      )}
    </div>
  )
}
