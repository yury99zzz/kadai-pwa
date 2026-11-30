import { choicesOf, makeEntry, slugOf } from './response'
import { SLUG, type QuizItem, type ResponseEntry, type ResponseValue, type SessionItem } from './types'

export type AnswerIdentity = {
  id: string; body: string; slug: string; choices: string[][]; blanks: [string, string, string[][]][]
}
export type SharedAnswer = {
  identity: AnswerIdentity
  response: ResponseValue
  lines: { label: string; answers: string[] }[]
}
export type SharedAnswers = {
  answers: SharedAnswer[]; all_correct_detected: boolean; conflicts: number; checked_at: string | null
}

export function answerIdentity(item: QuizItem): AnswerIdentity {
  const data = item.interaction_data ?? {}
  const pairs = (list: { id: string; item_body: string }[]) => list
    .map((c) => [String(c.id), c.item_body || ''])
    .sort((a, b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0)
  return {
    id: String(item.id), body: item.item_body || '', slug: slugOf(item),
    choices: pairs(choicesOf(data)),
    blanks: (data.blanks ?? []).map((b) => [String(b.id), b.answer_type || '', pairs(b.choices ?? [])]),
  }
}

export function findSharedAnswer(item: QuizItem, shared: SharedAnswers | null): SharedAnswer | undefined {
  const identity = JSON.stringify(answerIdentity(item))
  return shared?.answers.find((a) => JSON.stringify(a.identity) === identity)
}

export function sharedEntries(items: SessionItem[], shared: SharedAnswers | null): ResponseEntry[] | null {
  if (!shared?.all_correct_detected || shared.conflicts > 0) return null
  const questions = items.filter((i) => slugOf(i.item) !== SLUG.noInteraction)
  if (!questions.length) return null
  const out: ResponseEntry[] = []
  for (const item of questions) {
    const answer = findSharedAnswer(item.item, shared)
    if (!answer || answer.response === null) return null
    out.push(makeEntry(item, answer.response))
  }
  return out
}
