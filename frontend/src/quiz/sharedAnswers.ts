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
  verified?: boolean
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
  }).filter((answer, i, list) => {
    // 先生が途中で直した問題は、正答が同じなら一番新しいものだけを出す
    const key = identityKey(answer.identity), same = (a: SharedAnswer) => canonical({ response: a.response, lines: a.lines })
    return key === null || !list.some((other, n) => n !== i && identityKey(other.identity) === key && same(other) === same(answer)
      && (other.identity.id.length - answer.identity.id.length || (other.identity.id > answer.identity.id ? 1 : -1)) > 0)
  })
}

export function findSharedAnswer(item: SessionItem, shared: SharedAnswers | null): SharedAnswer | undefined {
  const identity = matchingIdentity(answerIdentity(item))
  const matches = shared?.answers.filter((a) => matchingIdentity(a.identity) === identity) ?? []
  const verified = matches.filter(a => a.response !== null)
  const candidates = verified.length ? verified : matches
  if (new Set(candidates.map(a => canonical({ response: a.response, lines: a.lines }))).size !== 1) return undefined
  return candidates[0]
}

/** 画像の配信先・パスを維持し、既知の署名パラメータだけを除外する。元リンク属性だけでは同一視しない。 */
export function matchingIdentity(identity: AnswerIdentity): string {
  const normalize = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(normalize)
    if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, normalize(v)]))
    if (typeof value !== 'string') return value
    return value.replace(/<img\b[^>]*>/gi, tag => tag.replace(/\bsrc=(["'])(.*?)\1/i, (attr, quote, src) => {
      try {
        const url = new URL(src.replace(/&amp;/g, '&'))
        if (url.protocol !== 'https:') return attr
        let keys: string[] = []
        if (url.hostname.endsWith('.cloudfront.net')) keys = ['Signature', 'Policy', 'Key-Pair-Id', 'Expires']
        if (url.hostname.endsWith('.instructure.com') && /\/files\/\d+(?:\/|$)/.test(url.pathname)) keys = ['verifier', 'download_frd']
        // Canvas のファイル配信（inst-fs）：URL の token は受験者ごとに違う（2026-12-11 実測）。同じ配信先・同じファイルの時だけ外す
        if (url.hostname.endsWith('.inscloudgate.net') && /^\/files\/[0-9a-f-]{36}\//.test(url.pathname)) keys = ['token']
        if (!keys.some(k => url.searchParams.has(k))) return attr
        keys.forEach(k => url.searchParams.delete(k))
        url.searchParams.sort()
        return `src=${quote}${url.toString()}${quote}`
      } catch { return attr }
    }))
  }
  return canonical(normalize(identity))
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

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

/** 先生が問題を直しても変わらない目印。サーバーの quiz_responses._question_key と同じ作り方 */
function identityKey(identity: AnswerIdentity): string | null {
  const names = identity.blanks.map((b) => b[0])
  const own = identity.choices.map((c) => c[0])
  const main = names.length ? names : own
  if (!main.length || !main.every((x) => UUID.test(x))) return null
  const options = [...own, ...identity.blanks.flatMap((b) => b[2].map((c) => c[0]))]
  return [identity.slug, names.join(','), options.sort().join(',')].join('|')
}
export const questionKey = (si: SessionItem): string | null => identityKey(answerIdentity(si))

/** 正解と採点された回答が、まだ確認できていない問題の番号 */
export function withoutAnswer(items: SessionItem[], shared: SharedAnswers | null): number[] {
  return items.filter((i) => slugOf(i.item) !== SLUG.noInteraction && (findSharedAnswer(i, shared)?.response ?? null) === null).map((i) => i.question_number)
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
