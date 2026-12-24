import { useEffect, useRef, type ReactNode, type RefObject } from 'react'
import { fillNote, unconfirmed, type BulkFill, type FilledQuestion } from './bulkFill'
import type { ResponseEntry } from './types'

/** 結果やエラーが画面の外に出た時だけ、見える所まで動かす（下のメニューに隠れる分も外とみなす） */
export function useReveal<T extends HTMLElement>(key: unknown): RefObject<T> {
  const ref = useRef<T>(null)
  useEffect(() => {
    const el = ref.current
    if (!key || !el) return
    const r = el.getBoundingClientRect()
    if (r.top >= 70 && r.bottom <= innerHeight - 110) return
    el.scrollIntoView({ block: r.height > innerHeight - 200 ? 'start' : 'center' })
  }, [key])
  return ref
}

export const questionAnchor = (position: number) => `quiz-at-${position}`

function jump(position: number) {
  const el = document.getElementById(questionAnchor(position))
  if (!el) return
  el.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  el.focus({ preventScroll: true })
}

function List({ title, rows }: { title: string; rows: { position: number; number: number; note: string }[] }): ReactNode {
  if (!rows.length) return null
  return (
    <>
      <p className="quiz-fill-title">{title}</p>
      <ul>
        {rows.map((r) => (
          <li key={r.position}>
            <button type="button" onClick={() => jump(r.position)}>
              <strong>問{r.number}</strong>
              <span>{r.note}</span>
            </button>
          </li>
        ))}
      </ul>
    </>
  )
}

/** 提出の前の注意。一括入力で入れたまま、まだ変えていない問題 */
export function UnconfirmedNote({ rows }: { rows: FilledQuestion[] }) {
  const line = (text: string, found: FilledQuestion[]) => found.length > 0 && <p style={{ margin: '6px 0 0' }}>{text}：問{found.map((f) => f.number).join('、')}</p>
  return (
    <>
      {line('どこかが違うと分かっている多数派のままの問題', rows.filter((f) => f.rejected))}
      {line('先生が途中で直していて、今も正解かは未確認の問題', rows.filter((f) => f.revised))}
      {line('多数派のままで、正解かは未確認の問題', rows.filter((f) => !f.rejected && !f.revised && f.kind === 'majority'))}
    </>
  )
}

/** 一括入力の結果。押したボタンのすぐ下に出す。問題を押すと、その問題へ移る。自分で答えた問題は一覧から消える */
export default function BulkFillReport({ fill, entries, missing }: { fill: BulkFill; entries: Record<number, ResponseEntry>; missing: number[] }) {
  const ref = useReveal<HTMLDivElement>(fill)
  const unsure = unconfirmed(fill, entries)
  const sure = fill.filled.filter((f) => f.kind === 'correct' && !f.partial).length
  return (
    <div className="quiz-fill" role="status" ref={ref} data-testid="bulk-fill-report">
      <p>
        <strong>{fill.filled.length ? `${fill.total}問のうち${fill.filled.length}問に入れました。` : '入れられる回答がありませんでした。'}</strong>
        {sure > 0 && `正解が確認できた回答は${sure}問です。`}まだ提出していません。
      </p>
      <List title="正解になっていない多数派を入れた問題" rows={unsure.filter((f) => f.rejected).map((f) => ({ ...f, note: fillNote(f) }))} />
      <List title="先生が途中で直した問題（今も正解かは未確認）" rows={unsure.filter((f) => f.revised).map((f) => ({ ...f, note: fillNote(f) }))} />
      <List title="多数派を入れた問題（正解かは未確認）" rows={unsure.filter((f) => !f.rejected && !f.revised && f.kind === 'majority').map((f) => ({ ...f, note: fillNote(f) }))} />
      <List title="空欄が残っている問題" rows={unsure.filter((f) => !f.rejected && f.kind === 'correct').map((f) => ({ ...f, note: fillNote(f) }))} />
      <List title="自分で答える問題" rows={fill.skipped.filter((s) => missing.includes(s.number)).map((s) => ({ ...s, note: s.reason }))} />
      <List title="自分の回答を残した問題" rows={fill.kept.map((k) => ({ ...k, note: '多数派とは違う回答です' }))} />
    </div>
  )
}
