// 小テストの一括入力（spec「一括入力」）。純粋な関数。通信も提出もしない。
// 1問ずつ、正解と採点された回答 → 多数派 の順に入れる。入れられない問題は、理由をつけて残す。
import { choiceByText, NUMBER, plainText } from './classicAutofill'
import { blanksOf, choicesOf, hasResponse, makeEntry, slugOf, textToHtml } from './response'
import { canonical, findSharedAnswer, questionKey, type SharedAnswers } from './sharedAnswers'
import { SLUG, type BlankValue, type ResponseEntry, type ResponseValue, type SessionItem } from './types'

export type SuggestedRow = { label: string; values: string[] }
export type SuggestedQuestion = {
  id: string; kind: 'correct' | 'majority' | 'none'; supporters: number; answered: number
  tied: boolean; rejected: boolean; rows: SuggestedRow[]
  /** 先生が問題を直しても変わらない目印（New Quizzes だけ） */
  key?: string | null
  /** 先生が問題を直す前（before）・直した後（after）の問題での正解。この問題で正解かは未確認 */
  revised?: Revised
}
export type Revised = 'before' | 'after' | null
export type SuggestedAnswers = { questions: SuggestedQuestion[]; checked_at: string | null }

export type FilledQuestion = {
  position: number; number: number; kind: 'correct' | 'majority'; supporters: number; answered: number
  tied: boolean; rejected: boolean; revised: Revised
  /** 空欄の一部だけ入れた */
  partial: boolean
}
export type SkippedQuestion = { position: number; number: number; reason: string }
export type BulkFill = {
  total: number; entries: ResponseEntry[]; filled: FilledQuestion[]; skipped: SkippedQuestion[]
  /** 自分で答えていたので、多数派を入れずに残した問題 */
  kept: { position: number; number: number }[]
}

/** 回答を保存していないため、一括入力できない形式 */
function unsupportedReason(si: SessionItem): string | null {
  const classic = si.item.properties?.classic_type
  if (classic === 'essay_question' || (!classic && slugOf(si.item) === SLUG.essay)) return '記述は対象外です'
  if (classic === 'multiple_answers_question') return '複数選択は対象外です'
  switch (slugOf(si.item)) {
    case SLUG.ordering: return '並べ替えは対象外です'
    case SLUG.categorization: return '分類は対象外です'
    case SLUG.hotSpot: return '画像の場所を選ぶ問題は対象外です'
    case SLUG.formula: return '数式を計算する問題は対象外です'
    case SLUG.fileUpload: return 'ファイルの提出は対象外です'
    default: return null
  }
}

const only = (rows: SuggestedRow[]) => (rows.length === 1 && rows[0].label === '' ? rows[0].values : null)

/** サーバー（quiz_answers._match_label）と同じ作り方 */
function matchLabel(body: string, n: number): string {
  const text = [...plainText(body)]
  return text.length > 24 ? `${text.slice(0, 24).join('')}…` : text.join('') || `組${n + 1}`
}

/** 文字で持っている回答を、今の問題の選択肢・空欄に直す。1つに決まらないものは入れない */
function valueFrom(si: SessionItem, rows: SuggestedRow[]): { value: ResponseValue; partial: boolean } | null {
  const data = si.item.interaction_data ?? {}
  const classic = !!si.item.properties?.classic_type
  const values = only(rows)
  const single = values?.length === 1 && values[0].trim() !== '' ? values[0] : null
  const whole = (value: ResponseValue) => (value === null ? null : { value, partial: false })
  switch (slugOf(si.item)) {
    case SLUG.choice:
      return single === null ? null : whole(choiceByText(choicesOf(data), single))
    case SLUG.trueFalse: {
      if (single === null) return null
      if (['正', '正しい', plainText(data.true_choice ?? '')].includes(single)) return whole(true)
      return ['誤', '誤り', plainText(data.false_choice ?? '')].includes(single) ? whole(false) : null
    }
    case SLUG.multiAnswer: {
      const ids = (values ?? []).map((v) => choiceByText(choicesOf(data), v))
      return ids.length && ids.every((x): x is string => x !== null) && new Set(ids).size === ids.length ? whole(ids) : null
    }
    case SLUG.numeric:
      return single !== null && NUMBER.test(single.trim()) ? whole(single.trim()) : null
    case SLUG.essay: // クラシックの短答だけ（記述は unsupportedReason で外している）
      return single === null ? null : whole(textToHtml(single))
    case SLUG.fillBlank:
    case SLUG.richFillBlank: {
      const blanks = blanksOf(data)
      const out: BlankValue[] = []
      blanks.forEach((b, n) => {
        const found = rows.filter((r) => r.label === (classic ? `空欄 ${b.id}` : `空欄${n + 1}`))
        const text = found.length === 1 && found[0].values.length === 1 ? found[0].values[0] : ''
        if (text.trim() === '') return
        const typed = b.answer_type === 'openEntry' || b.answer_type === ''
        const value = typed ? text : choiceByText(b.choices ?? data.word_bank_choices ?? [], text)
        if (value !== null) out.push({ id: String(b.id), value, type: 'Text' })
      })
      return out.length ? { value: out, partial: out.length < blanks.length } : null
    }
    case SLUG.matching: {
      const questions = data.questions ?? []
      const labels = questions.map((q, n) => matchLabel(q.item_body ?? '', n))
      const out: Record<string, string> = {}
      questions.forEach((q, n) => {
        const found = rows.filter((r) => r.label === labels[n])
        if (labels.filter((l) => l === labels[n]).length !== 1 || found.length !== 1 || found[0].values.length !== 1) return
        const hits = [...new Set(data.answers ?? [])].filter((a) => plainText(a) === found[0].values[0])
        if (hits.length === 1) out[q.id] = hits[0]
      })
      const n = Object.keys(out).length
      return n ? { value: out, partial: n < questions.length } : null
    }
    default:
      return null
  }
}

const asBefore = (q: SuggestedQuestion | undefined): SuggestedQuestion | undefined =>
  q?.kind === 'correct' ? { ...q, kind: 'majority', revised: 'before' } : q

export function bulkFill(
  items: SessionItem[],
  suggested: SuggestedAnswers | null,
  options: { shared?: SharedAnswers | null; current?: Record<number, ResponseEntry>; previous?: BulkFill | null } = {},
): BulkFill {
  const questions = items.filter((i) => slugOf(i.item) !== SLUG.noInteraction)
  const byId = new Map((suggested?.questions ?? []).map((q) => [q.id, q]))
  // 先生が問題を直した直後は、同じIDで出した人がまだいない。目印が同じ中で一番新しい問題の回答を使う（正解とは扱わない）
  const byKey = new Map((suggested?.questions ?? []).filter((q) => q.key).sort((a, b) => a.id.length - b.id.length || (a.id < b.id ? -1 : 1)).map((q) => [q.key, q]))
  const out: BulkFill = { total: questions.length, entries: [], filled: [], skipped: [], kept: [] }
  // 前の一括入力で入れたままの回答は、自分の回答とみなさない（新しい多数派に入れ替えてよい）
  const put = new Map((options.previous?.entries ?? []).map((e) => [e.position, canonical(e.userResponse.value)]))
  for (const si of questions) {
    const at = { position: si.position, number: si.question_number }
    const skip = (reason: string) => out.skipped.push({ ...at, reason })
    const known = findSharedAnswer(si, options.shared ?? null)
    if (known && known.response !== null) {
      out.entries.push(makeEntry(si, known.response))
      out.filled.push({ ...at, kind: 'correct', supporters: 0, answered: 0, tied: false, rejected: false, revised: null, partial: false })
      continue
    }
    const unsupported = unsupportedReason(si)
    if (unsupported) { skip(unsupported); continue }
    const key = questionKey(si)
    const q = byId.get(String(si.item.id)) ?? asBefore(key ? byKey.get(key) : undefined)
    if (!q) { skip('まだ回答がありません'); continue }
    if (q.kind === 'none') { skip('出ている回答は、すべて不正解でした'); continue }
    const made = valueFrom(si, q.rows)
    if (!made) { skip('みんなの回答が、今の問題の選択肢と合いません'); continue }
    const mine = options.current?.[si.position]?.userResponse.value
    const sure = q.kind === 'correct' && !made.partial
    if (!sure && hasAny(si, mine) && canonical(mine) !== canonical(made.value) && canonical(mine) !== put.get(si.position)) { out.kept.push(at); continue }
    out.entries.push(makeEntry(si, made.value))
    out.filled.push({ ...at, kind: q.kind, supporters: q.supporters, answered: q.answered, tied: q.tied, rejected: q.rejected, revised: q.revised ?? null, partial: made.partial })
  }
  return out
}

/** 1つでも自分で入れてあるか（穴埋めは一部だけでも「入れてある」とみなし、上書きしない） */
function hasAny(si: SessionItem, value: ResponseValue | undefined): boolean {
  if (value === undefined || value === null) return false
  if (Array.isArray(value) && [SLUG.fillBlank, SLUG.richFillBlank].includes(slugOf(si.item) as never)) return (value as BlankValue[]).some((b) => !!b.value)
  if (slugOf(si.item) === SLUG.matching) return Object.values(value as Record<string, string>).some((x) => x !== '')
  return hasResponse(si.item, value)
}

/** 全問に、正解と採点された回答が入ったか。クラシックで最終確認まで進めてよいのは、この時だけ */
export function allCorrect(fill: BulkFill): boolean {
  return fill.total > 0 && fill.filled.length === fill.total && fill.filled.every((f) => f.kind === 'correct' && !f.partial)
}

/** 多数派を入れたまま、まだ変えていない問題（提出の前にもう一度知らせる） */
export function unconfirmed(fill: BulkFill | null, entries: Record<number, ResponseEntry>): FilledQuestion[] {
  if (!fill) return []
  const put = new Map(fill.entries.map((e) => [e.position, canonical(e.userResponse.value)]))
  return fill.filled.filter((f) => (f.kind === 'majority' || f.partial) && canonical(entries[f.position]?.userResponse.value) === put.get(f.position))
}

export function fillNote(f: FilledQuestion): string {
  // 1〜2人だけの多数派は外れやすい（過去の受験データで、当たり2・外れ4）
  const same = !f.answered ? '' : f.answered === 1 ? 'まだ1人の回答だけです' : `${f.answered}人中${f.supporters}人の回答${f.answered < 3 ? '（まだ人数が少ないです）' : ''}`
  return [f.rejected && 'どこかが違います', f.revised && `問題が直され${f.revised === 'before' ? 'る前' : 'た後'}の正解です`, same, f.tied && '同じ人数の回答がほかにもあります', f.partial && '空欄の一部だけ入れました'].filter(Boolean).join('。')
}
