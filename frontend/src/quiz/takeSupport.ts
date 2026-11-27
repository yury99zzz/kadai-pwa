// アプリ内受験の補助（純粋な関数）。対応形式の判定と、端末の下書き（localStorage）。
// 下書きはこの端末にだけ残る。サーバーへの自動保存はしない（spec「将来の拡張7」）。

import { makeEntry, slugOf } from './response'
import { SLUG, type ResponseEntry, type ResponseValue, type SessionItem } from './types'

/** アプリで答えられる形式。ここにないもの（ファイル提出・未知の形式）が1つでもあれば、アプリでは提出させない */
const ANSWERABLE = new Set<string>([
  SLUG.choice,
  SLUG.multiAnswer,
  SLUG.trueFalse,
  SLUG.ordering,
  SLUG.matching,
  SLUG.categorization,
  SLUG.fillBlank,
  SLUG.richFillBlank,
  SLUG.numeric,
  SLUG.formula,
  SLUG.essay,
  SLUG.hotSpot,
  SLUG.noInteraction,
])

export function unsupportedItems(items: SessionItem[]): SessionItem[] {
  return items.filter((s) => !ANSWERABLE.has(slugOf(s.item)))
}

const KEY_PREFIX = 'quizdraft:'

export function draftKey(quizSessionId: string): string {
  return `${KEY_PREFIX}${quizSessionId}`
}

type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>

export function loadDraft(storage: StorageLike, quizSessionId: string): Record<number, ResponseValue> {
  try {
    const raw = storage.getItem(draftKey(quizSessionId))
    if (!raw) return {}
    const j = JSON.parse(raw) as Record<string, ResponseValue>
    const out: Record<number, ResponseValue> = {}
    for (const [k, v] of Object.entries(j)) if (/^\d+$/.test(k)) out[Number(k)] = v
    return out
  } catch {
    return {}
  }
}

export function saveDraft(storage: StorageLike, quizSessionId: string, entries: Record<number, ResponseEntry>): void {
  try {
    const j: Record<string, ResponseValue> = {}
    for (const [pos, e] of Object.entries(entries)) j[pos] = e.userResponse.value
    storage.setItem(draftKey(quizSessionId), JSON.stringify(j))
  } catch {
    /* 容量超過・無効化は無視（下書きが残らないだけ） */
  }
}

export function clearDraft(storage: StorageLike, quizSessionId: string): void {
  try {
    storage.removeItem(draftKey(quizSessionId))
  } catch {
    /* 無視 */
  }
}

/**
 * 画面に出す回答の初期値。サーバーに保存済みの答え（再開用）に、この端末の下書きを重ねる（下書きが新しいので優先）。
 * 問題にない position は捨てる。
 */
export function initialEntries(
  items: SessionItem[],
  resume: Map<number, unknown>,
  draft: Record<number, ResponseValue>,
  now = Date.now(),
): Record<number, ResponseEntry> {
  const out: Record<number, ResponseEntry> = {}
  for (const s of items) {
    const fromDraft = draft[s.position]
    const value = fromDraft !== undefined ? fromDraft : (resume.get(s.position) as ResponseValue | undefined)
    if (value !== undefined) out[s.position] = makeEntry(s, value, { now })
  }
  return out
}
