// Classic の「正解が確認できた回答」の一括入力（spec「クラシックの一括入力」）。純粋な関数。通信はしない。
// 材料は「みんなの回答」と同じ種類のデータで、設問全体が正解と採点された回答だけをサーバーが返す。
// 全問題について材料がそろい、選択肢・空欄が現在の問題と一意に対応した時だけ入力する（1問でも欠ければ何も入力しない）。
import { blanksOf, choicesOf, makeEntry, slugOf } from './response'
import { SLUG, type BlankValue, type Choice, type ResponseEntry, type ResponseValue, type SessionItem } from './types'

export type VerifiedRow = { label: string; values: string[] }
export type VerifiedQuestion = { id: string; supporters: number; rows: VerifiedRow[] }
export type VerifiedAnswers = { questions: VerifiedQuestion[]; checked_at: string | null }

/** 一括入力に使える形式。複数選択・記述は、回答の形が未確認、または手採点のため使わない */
const FILLABLE = new Set([
  'multiple_choice_question', 'true_false_question', 'short_answer_question', 'numerical_question',
  'fill_in_multiple_blanks_question', 'multiple_dropdowns_question',
])

const ENTITIES: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' }

/** サーバー（quiz_responses._text）と同じ作り方：タグを外し、文字参照を戻し、空白を1つにそろえる */
export function plainText(html: string): string {
  return html.replace(/<[^>]*>/g, '')
    .replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, e: string) => {
      if (e[0] === '#') {
        const code = e[1].toLowerCase() === 'x' ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10)
        return Number.isFinite(code) && code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : m
      }
      return ENTITIES[e.toLowerCase()] ?? m
    })
    .replace(/\s+/g, ' ').trim()
}

export type AutofillResult =
  | { ok: true; entries: ResponseEntry[]; supporters: number }
  | { ok: false; reason: string; matched: number; total: number }

function uniqueChoice(choices: Choice[], text: string): string | null {
  const hits = choices.filter((c) => plainText(c.item_body || '') === text)
  return hits.length === 1 ? String(hits[0].id) : null
}

const NUMBER = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/

/** 1問ぶんの回答を作る。作れなければ null（理由は呼び出し側で「確認できない」とまとめる） */
function valueFor(si: SessionItem, q: VerifiedQuestion): ResponseValue | null {
  const kind = String(si.item.properties?.classic_type ?? '')
  const data = si.item.interaction_data ?? {}
  const single = q.rows.length === 1 && q.rows[0].label === '' && q.rows[0].values.length === 1 ? q.rows[0].values[0] : null
  switch (kind) {
    case 'multiple_choice_question':
    case 'true_false_question':
      return single === null ? null : uniqueChoice(choicesOf(data), single)
    case 'short_answer_question':
      return single !== null && single.trim() !== '' ? single : null
    case 'numerical_question':
      return single !== null && NUMBER.test(single.trim()) ? single.trim() : null
    case 'fill_in_multiple_blanks_question':
    case 'multiple_dropdowns_question': {
      const blanks = blanksOf(data)
      if (!blanks.length || q.rows.length !== blanks.length) return null
      const out: BlankValue[] = []
      for (const b of blanks) {
        const rows = q.rows.filter((r) => r.label === `空欄 ${b.id}`)
        if (rows.length !== 1 || rows[0].values.length !== 1 || rows[0].values[0].trim() === '') return null
        const text = rows[0].values[0]
        const value = kind === 'multiple_dropdowns_question' ? uniqueChoice(b.choices ?? [], text) : text
        if (value === null) return null
        out.push({ id: String(b.id), value, type: 'Text' })
      }
      return out
    }
    default:
      return null
  }
}

export function autofillEntries(items: SessionItem[], verified: VerifiedAnswers | null): AutofillResult {
  const questions = items.filter((i) => slugOf(i.item) !== SLUG.noInteraction)
  const total = questions.length
  if (!verified || !total) return { ok: false, reason: '正解が確認できた回答がまだありません。', matched: 0, total }
  const byId = new Map(verified.questions.map((q) => [q.id, q]))
  const entries: ResponseEntry[] = []
  let supporters = Infinity
  for (const si of questions) {
    const kind = String(si.item.properties?.classic_type ?? '')
    const q = byId.get(String(si.item.id))
    const value = q && FILLABLE.has(kind) ? valueFor(si, q) : null
    if (value === null || !q) continue
    entries.push(makeEntry(si, value))
    supporters = Math.min(supporters, q.supporters)
  }
  if (entries.length !== total) {
    return { ok: false, matched: entries.length, total,
      reason: `${total}問のうち${entries.length}問しか、正解が確認できた回答がありません。全問題で確認できた時だけ一括入力できます。` }
  }
  return { ok: true, entries, supporters }
}

/** 最終確認の一覧用：問題番号と、入力する回答の文字（選択肢は文字に直す） */
export function describeEntries(items: SessionItem[], entries: ResponseEntry[]): { number: number; text: string }[] {
  const byPosition = new Map(entries.map((e) => [e.position, e]))
  return items.flatMap((si) => {
    const e = byPosition.get(si.position)
    if (!e) return []
    const value = e.userResponse.value
    const data = si.item.interaction_data ?? {}
    const label = (choices: Choice[], id: string) => plainText(choices.find((c) => String(c.id) === id)?.item_body ?? id)
    let text: string
    if (Array.isArray(value)) {
      text = (value as BlankValue[]).map((b) => {
        const blank = blanksOf(data).find((x) => x.id === b.id)
        const shown = blank?.answer_type === 'dropdown' ? label(blank.choices ?? [], String(b.value)) : String(b.value ?? '')
        return `${b.id}：${shown}`
      }).join('、')
    } else if (slugOf(si.item) === SLUG.choice) {
      text = label(choicesOf(data), String(value))
    } else {
      text = String(value ?? '')
    }
    return [{ number: si.question_number, text }]
  })
}
