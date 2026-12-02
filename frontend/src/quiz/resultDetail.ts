// 結果画面の「あなたの答えと正解」。結果（session_item_results の scored_data）から作る純粋な関数。
// 根拠: docs/reference/new-quizzes-api/taking-flow.md §13（過去の提出済み22件の実測）。
// - 選択: scored_data.value = {<選択肢ID>: {result_score, user_responded}}。不正解のとき正解の選択肢（result_score>0）も入る
// - 数値: value = {correct_answer, user_response, result_score}
// - 穴埋め: 空欄ごと {correct, value:{<選択肢ID>:{result_score, user_responded}}}
// 正解が返らない小テスト（先生の設定）では、あなたの答えと正誤だけを出す。分からない形は何も出さない。

import { plainText } from './html'
import type { ItemResult } from './nqClient'
import { blanksOf, choicesOf, slugOf } from './response'
import { SLUG, type SessionItem } from './types'

type Scored = Record<string, any> | null | undefined
export type DetailLine = { label: string; mine: string | null; correct: string | null; ok: boolean | null }

export function summarizeCorrectAnswers(items: SessionItem[], results: ItemResult[]) {
  const questions = items.filter((item) => slugOf(item.item) !== SLUG.noInteraction)
  const resultsByPosition = new Map(results.map((result) => [result.position, result]))
  const correctCount = questions.filter((question) => resultsByPosition.get(question.position)?.scored_data?.correct === true).length
  return { correctCount, allCorrect: correctCount > 0 && correctCount === questions.length }
}

function textOf(choices: { id: string; item_body: string }[], id: string): string {
  const c = choices.find((x) => x.id === id)
  return c ? plainText(c.item_body) || '（空）' : ''
}

/** {<選択肢ID>: {result_score, user_responded}} から「選んだもの」と「正解のもの」を取り出す */
function pick(value: Record<string, any> | undefined, choices: { id: string; item_body: string }[]) {
  const mine: string[] = []
  const correct: string[] = []
  for (const [id, v] of Object.entries(value ?? {})) {
    if (!v || typeof v !== 'object') continue
    const t = textOf(choices, id)
    if (!t) continue
    if (v.user_responded) mine.push(t)
    if (typeof v.result_score === 'number' && v.result_score > 0) correct.push(t)
  }
  return { mine, correct }
}

export function resultDetail(item: SessionItem, scored: Scored): DetailLine[] {
  if (!scored || typeof scored !== 'object') return []
  const it = item.item
  const slug = slugOf(it)
  const data = it.interaction_data ?? {}
  const value = scored.value as Record<string, any> | undefined
  if (!value || typeof value !== 'object') return []

  if (slug === SLUG.choice || slug === SLUG.multiAnswer || slug === SLUG.trueFalse) {
    const { mine, correct } = pick(value, choicesOf(data))
    if (mine.length === 0 && correct.length === 0) return []
    return [{ label: '', mine: mine.join('、') || null, correct: correct.length ? correct.join('、') : null, ok: typeof scored.correct === 'boolean' ? scored.correct : null }]
  }

  if (slug === SLUG.numeric) {
    const mine = value.user_response
    const correct = value.correct_answer
    if (mine === undefined && correct === undefined) return []
    return [{ label: '', mine: mine === undefined ? null : String(mine), correct: correct === undefined ? null : String(correct), ok: typeof scored.correct === 'boolean' ? scored.correct : null }]
  }

  if (slug === SLUG.richFillBlank || slug === SLUG.fillBlank) {
    const out: DetailLine[] = []
    blanksOf(data).forEach((b, i) => {
      const v = value[b.id]
      if (!v || typeof v !== 'object') return
      const { mine, correct } = pick(v.value, b.choices ?? [])
      out.push({ label: `空欄${i + 1}`, mine: mine.join('、') || null, correct: correct.length ? correct.join('、') : null, ok: typeof v.correct === 'boolean' ? v.correct : null })
    })
    return out
  }
  return []
}
