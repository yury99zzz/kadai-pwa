import { choicesOf, makeEntry, slugOf } from './response'
import { SLUG, type ResponseEntry, type ResponseValue, type SessionItem } from './types'
import type { QuizSessionJson } from './nqClient'

export type AnswerIdentity = {
  version: 2
  id: string; body: string; slug: string; choices: string[][]; blanks: [string, string, string[][]][]
  context: { stimulus: unknown; stimulus_key: string | null; properties: Record<string, unknown>; response_type: string | null; settings: Record<string, unknown> }
}
export type SharedAnswer = {
  identity: AnswerIdentity
  response: ResponseValue
  lines: { label: string; answers: string[] }[]
}
export type SharedAnswers = {
  answers: SharedAnswer[]; all_correct_detected: boolean; conflicts: number; checked_at: string | null
}

export function answerIdentity(sessionItem: SessionItem): AnswerIdentity {
  const item = sessionItem.item
  const data = item.interaction_data ?? {}
  const pairs = (list: { id: string; item_body: string }[]) => list
    .map((c) => [String(c.id), c.item_body || ''])
    .sort((a, b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0)
  return {
    version: 2, id: String(item.id), body: item.item_body || '', slug: slugOf(item),
    choices: pairs(choicesOf(data)),
    blanks: (data.blanks ?? []).map((b) => [String(b.id), b.answer_type || '', pairs(b.choices ?? [])]),
    context: { stimulus: sessionItem.stimulus ?? null, stimulus_key: sessionItem.stimulus_key ?? null,
      properties: item.properties ?? {}, response_type: item.user_response_type ?? null,
      settings: Object.fromEntries(Object.entries(data).filter(([k]) => !['choices', 'blanks', 'shuffled_order'].includes(k))) },
  }
}

export function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`
  if (value !== null && typeof value === 'object') return `{${Object.entries(value).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0).map(([k, v]) => `${JSON.stringify(k)}:${canonical(v)}`).join(',')}}`
  return JSON.stringify(value) ?? 'null'
}

// 一覧表示だけをまとめる。受験者ごとの画像URLは元のCanvasファイルで識別する。
// 自動提出には元の answers と厳密な identity を引き続き使う。
export function displayAnswers(answers: SharedAnswer[]): SharedAnswer[] {
  const seen = new Set<string>()
  return answers.filter((answer) => {
    const body = answer.identity.body.replace(/<img\b[^>]*>/gi, (tag) => {
      const original = tag.match(/\bdata-old-link=["'](\/courses\/\d+\/files\/\d+\/preview)["']/i)?.[1]
      return original ? tag.replace(/\bsrc=(["']).*?\1/i, `src="${original}"`) : tag
    })
    const key = canonical({ ...answer, identity: { ...answer.identity, body } })
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

export function findSharedAnswer(item: SessionItem, shared: SharedAnswers | null): SharedAnswer | undefined {
  const identity = canonical(answerIdentity(item))
  return shared?.answers.find((a) => canonical(a.identity) === identity)
}

export function sharedEntries(items: SessionItem[], shared: SharedAnswers | null): ResponseEntry[] | null {
  if (!shared?.all_correct_detected || shared.conflicts > 0) return null
  const questions = items.filter((i) => slugOf(i.item) !== SLUG.noInteraction)
  if (!questions.length) return null
  const out: ResponseEntry[] = []
  for (const item of questions) {
    const answer = findSharedAnswer(item, shared)
    if (!answer || answer.response === null) return null
    out.push(makeEntry(item, answer.response))
  }
  return out
}

export function completeItems(items: SessionItem[], session: QuizSessionJson): boolean {
  const expected = session.quiz?.quiz_entries_count
  return typeof expected === 'number' && Number.isInteger(expected) && expected > 0 && expected === items.length
    && new Set(items.map((i) => i.position)).size === items.length
    && items.every((i) => Number.isInteger(i.position) && i.position >= 0 && Boolean(i.item?.id))
}

export function submissionFingerprint(items: SessionItem[], entries: ResponseEntry[]): string {
  return canonical({ items: [...items].sort((a, b) => a.position - b.position).map((i) => [i.position, answerIdentity(i)]),
    entries: entries.map((e) => [e.position, e.itemId, e.userResponse.value]).sort((a, b) => Number(a[0]) - Number(b[0])) })
}

export function retainMatchingEntries(previous: SessionItem[], current: SessionItem[], entries: Record<number, ResponseEntry>): Record<number, ResponseEntry> {
  const old = new Map(previous.map((i) => [i.position, canonical(answerIdentity(i))]))
  return Object.fromEntries(current.filter((i) => entries[i.position] && old.get(i.position) === canonical(answerIdentity(i)))
    .map((i) => [i.position, entries[i.position]]))
}
