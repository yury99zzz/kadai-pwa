// 問題の種類ごとの回答の作り方・判定・送信本文（純粋な関数。通信はしない）。
// 回答の形の根拠: docs/reference/new-quizzes-api/taking-flow.md §4（SDK の getDefaultUserResponse / hasResponse）。

import { decodeEntities } from './html'
import {
  SLUG,
  type Blank,
  type BlankValue,
  type CategoryValue,
  type Choice,
  type InteractionData,
  type Point,
  type QuizItem,
  type ResponseEntry,
  type ResponseValue,
  type SessionItem,
  type UserResponse,
} from './types'

export function slugOf(item: QuizItem): string {
  return item.interaction_type?.slug ?? ''
}

/**
 * 選択肢を、サーバーが返した順のまま配列にする。
 * 並び順（シャッフル）は受験セッションごとにサーバーが決めるので、position では並べ直さない。
 * オブジェクト形（ordering）は、shuffled_order があればその順、なければ出てきた順。
 */
export function choicesOf(data: InteractionData): Choice[] {
  const c = data.choices
  if (Array.isArray(c)) return c
  if (c && typeof c === 'object') {
    const order = Array.isArray(data.shuffled_order) ? data.shuffled_order : Object.keys(c)
    return order.map((id) => c[id]).filter((x): x is Choice => !!x)
  }
  return []
}

export function blanksOf(data: InteractionData): Blank[] {
  return Array.isArray(data.blanks) ? data.blanks : []
}

/** 回答が何もない状態の値（SDK の getDefaultUserResponse に合わせる。選択式・○×は「未回答」= null） */
export function defaultValue(item: QuizItem): ResponseValue {
  const data = item.interaction_data ?? {}
  switch (slugOf(item)) {
    case SLUG.multiAnswer:
      return []
    case SLUG.ordering:
      return choicesOf(data).map((c) => c.id)
    case SLUG.matching:
      return {}
    case SLUG.categorization:
      return (data.category_order ?? Object.keys(data.categories ?? {})).map((id) => ({ id, value: [], type: 'ArrayText' as const }))
    case SLUG.fillBlank:
    case SLUG.richFillBlank:
    case SLUG.fileUpload:
      return []
    case SLUG.numeric:
    case SLUG.formula:
    case SLUG.essay:
      return ''
    default:
      return null
  }
}

/** 回答済みか（SDK の hasResponse と同じ基準。未回答の確認ダイアログと、回答済みの印に使う） */
export function hasResponse(item: QuizItem, value: ResponseValue | undefined): boolean {
  if (value === null || value === undefined) return false
  const data = item.interaction_data ?? {}
  switch (slugOf(item)) {
    case SLUG.noInteraction:
      return true
    case SLUG.multiAnswer:
    case SLUG.fileUpload:
      return Array.isArray(value) && value.length > 0
    case SLUG.matching: {
      const v = value as Record<string, string>
      return (data.questions ?? []).length === Object.keys(v).length && Object.values(v).every((x) => x !== '')
    }
    case SLUG.categorization:
      return (value as CategoryValue[]).some((c) => c.value.length > 0)
    case SLUG.fillBlank:
    case SLUG.richFillBlank:
      return blanksOf(data).length === (value as BlankValue[]).filter((b) => b.value).length
    case SLUG.ordering:
      return Array.isArray(value)
    case SLUG.hotSpot:
      return Array.isArray(value) ? value.length > 0 : typeof value === 'object' && Object.keys(value as object).length > 0
    case SLUG.numeric:
    case SLUG.formula:
    case SLUG.essay:
      return typeof value === 'string' && value.trim() !== ''
    default:
      // choice・true-false（false は回答）
      return value !== ''
  }
}

export function toggleMulti(current: ResponseValue | undefined, id: string): string[] {
  const list = Array.isArray(current) ? ([...current] as string[]) : []
  const i = list.indexOf(id)
  if (i >= 0) list.splice(i, 1)
  else list.push(id)
  return list
}

/** 並べ替え：index の要素を delta（-1 で上・+1 で下）だけ動かす。端なら変えない */
export function moveOrdering(ids: string[], index: number, delta: -1 | 1): string[] {
  const j = index + delta
  if (index < 0 || index >= ids.length || j < 0 || j >= ids.length) return ids
  const next = [...ids]
  ;[next[index], next[j]] = [next[j], next[index]]
  return next
}

/** 空欄の回答を差し替える（SDK と同じく、同じ空欄を取り除いて末尾に足す。空文字は「未入力」で外す） */
export function setBlank(current: ResponseValue | undefined, blankId: string, value: string): BlankValue[] {
  const rest = (Array.isArray(current) ? (current as BlankValue[]) : []).filter((b) => b.id !== blankId)
  return value === '' ? rest : [...rest, { id: blankId, value, type: 'Text' }]
}

export function blankValue(current: ResponseValue | undefined, blankId: string): string {
  const found = (Array.isArray(current) ? (current as BlankValue[]) : []).find((b) => b.id === blankId)
  return found?.value ?? ''
}

/** 組み合わせ：質問に対する答えを設定する（空なら外す） */
export function setMatch(current: ResponseValue | undefined, questionId: string, answer: string): Record<string, string> {
  const next = { ...(current && typeof current === 'object' && !Array.isArray(current) ? (current as Record<string, string>) : {}) }
  if (answer === '') delete next[questionId]
  else next[questionId] = answer
  return next
}

/** カテゴリ分け：distractor を categoryId のカテゴリへ移す（null なら未分類に戻す） */
export function setCategory(
  current: ResponseValue | undefined,
  categoryOrder: string[],
  distractorId: string,
  categoryId: string | null,
): CategoryValue[] {
  const base: CategoryValue[] = categoryOrder.map((id) => {
    const found = (Array.isArray(current) ? (current as CategoryValue[]) : []).find((c) => c.id === id)
    return { id, value: found ? found.value.filter((d) => d !== distractorId) : [], type: 'ArrayText' }
  })
  if (categoryId) {
    const target = base.find((c) => c.id === categoryId)
    if (target) target.value.push(distractorId)
  }
  return base
}

export function categoryOf(current: ResponseValue | undefined, distractorId: string): string {
  const found = (Array.isArray(current) ? (current as CategoryValue[]) : []).find((c) => c.value.includes(distractorId))
  return found?.id ?? ''
}

/**
 * ホットスポット：座標は画像の幅・高さに対する割合（0〜1）。
 * 点が1つだけの設定（hotspots_count が 1 か未指定）は {x,y}、複数なら配列（SDK と同じ）
 */
export function addHotspotPoint(current: ResponseValue | undefined, point: Point, hotspotsCount: number | undefined): Point | Point[] {
  const existing: Point[] = Array.isArray(current) ? (current as Point[]) : current && typeof current === 'object' && 'x' in current ? [current as Point] : []
  const max = hotspotsCount && hotspotsCount > 0 ? hotspotsCount : 1
  if (max === 1) return point
  return [...existing, point].slice(-max)
}

export function hotspotPoints(current: ResponseValue | undefined): Point[] {
  if (Array.isArray(current)) return (current as Point[]).filter((p) => typeof p?.x === 'number')
  if (current && typeof current === 'object' && 'x' in current) return [current as Point]
  return []
}

export function clamp01(n: number): number {
  return Math.min(1, Math.max(0, n))
}

/** 記述式：入力した文章を HTML の段落にする（SDK のリッチエディタの出力に合わせて HTML で送る） */
export function textToHtml(text: string): string {
  const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  if (text.trim() === '') return ''
  return text
    .split(/\n/)
    .map((line) => `<p>${esc(line) || '<br>'}</p>`)
    .join('')
}

const TAG = /<\/?[a-z][^>]*>/i
const BLOCK = 'p|div|li|h[1-6]|tr|blockquote|pre'

/** HTML の回答を、入力欄に戻す文章にする（再開時）。段落と <br> は改行にし、太字などの印は外して文字だけ残す */
export function htmlToText(html: string): string {
  if (!TAG.test(html)) return decodeEntities(html)
  const lines = html
    .replace(/>\s*\n\s*</g, '><')
    .replace(/\s*\n\s*/g, ' ')
    // 段落の最後の <br> は、画面では改行にならない（空の段落 <p><br></p> は1つの空行）
    .replace(new RegExp(`<br\\s*/?>(?=</(?:${BLOCK})>)`, 'gi'), '')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(new RegExp(`(?:</(?:${BLOCK})>)+`, 'gi'), '\n')
    .replace(new RegExp(`([^\\n>])(?=<(?:${BLOCK})\\b[^>]*>)`, 'gi'), '$1\n')
    .replace(/<\/?[a-z][^>]*>/gi, '')
  return decodeEntities(lines.replace(/\n$/, ''))
}

/** 入力欄に出せない書式（太字・画像・リンクなど）が入っているか。書き直すと消えることを伝えるために使う */
export function hasFormatting(html: string): boolean {
  return TAG.test(html.replace(/<\/?(?:p|div|br)\b[^>]*>/gi, ''))
}

export function makeEntry(
  sessionItem: SessionItem,
  value: ResponseValue,
  options: { properties?: Record<string, unknown>; invalid?: boolean; now?: number } = {},
): ResponseEntry {
  const userResponse: UserResponse = { value, properties: options.properties ?? {} }
  return {
    position: sessionItem.position,
    itemId: sessionItem.item.id,
    userResponse,
    clientTimestamp: options.now ?? Date.now(),
    invalid: options.invalid ?? false,
  }
}

/** 提出（POST …/submit）の本文の1問ぶん。2026-11-27 の実測（taking-flow.md §12）の形に合わせる */
export type SubmitEntry = {
  position: number
  itemId: string
  userResponse: { value: ResponseValue; properties?: Record<string, unknown> }
  clientTimestamp: number
  quizSessionId?: string
  id?: string
  invalid?: true
}

/**
 * 提出（POST …/submit）の本文。回答した問題ぶんだけを position 順に入れる。
 * 実測では userResponse は value だけ（properties・invalid は付かない）、quizSessionId と id（<qid>_<position>）が付き、
 * clientTimestamp は全問同じ値。properties は中身がある時だけ、invalid は true の時だけ付ける。
 */
export function buildSubmitBody(
  entries: ResponseEntry[],
  browserSessionId: string,
  options: { quizSessionId?: string; now?: number } = {},
): { session_item_responses: SubmitEntry[]; submission_source: string } {
  const { quizSessionId, now } = options
  const list = [...entries]
    .sort((a, b) => a.position - b.position)
    .map((e): SubmitEntry => {
      const userResponse: SubmitEntry['userResponse'] = { value: e.userResponse.value }
      if (Object.keys(e.userResponse.properties ?? {}).length > 0) userResponse.properties = e.userResponse.properties
      const out: SubmitEntry = {
        position: e.position,
        itemId: e.itemId,
        userResponse,
        clientTimestamp: now ?? e.clientTimestamp,
      }
      if (quizSessionId) {
        out.quizSessionId = quizSessionId
        out.id = `${quizSessionId}_${e.position}`
      }
      if (e.invalid) out.invalid = true
      return out
    })
  return { session_item_responses: list, submission_source: `browser_session_id:${browserSessionId}` }
}

/** 1問ずつ表示で戻れない設定の「次へ」の本文（POST …/session_item_responses/single_response_submit）。回答なしなら空 */
export function buildSingleResponseBody(entry: ResponseEntry | null): Record<string, unknown> {
  if (!entry) return {}
  return {
    sessionItemResponse: {
      itemId: entry.itemId,
      position: entry.position,
      userResponse: entry.userResponse,
      largeFormatResponse: null,
    },
  }
}

/** 未回答の問題番号（提出前の確認用。回答欄のない問題は除く。required のみ絞る指定もできる） */
export function unansweredNumbers(
  items: SessionItem[],
  entries: ResponseEntry[],
  options: { onlyRequired?: boolean } = {},
): number[] {
  const byPosition = new Map(entries.map((e) => [e.position, e]))
  return items
    .filter((s) => slugOf(s.item) !== SLUG.noInteraction && slugOf(s.item) !== '')
    .filter((s) => !options.onlyRequired || s.required)
    .filter((s) => !hasResponse(s.item, byPosition.get(s.position)?.userResponse.value))
    .map((s) => s.question_number)
    .sort((a, b) => a - b)
}
