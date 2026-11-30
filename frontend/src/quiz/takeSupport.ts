// アプリ内受験の補助（純粋な関数）。対応形式の判定と、端末の下書き（localStorage）。
// 下書きはこの端末にだけ残る。サーバーへの自動保存はしない（spec「将来の拡張7」）。

import { answerIdentity, canonical } from './sharedAnswers'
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

export function loadDraft(storage: StorageLike, quizSessionId: string, items: SessionItem[] = []): Record<number, ResponseValue> {
  try {
    const j = JSON.parse(storage.getItem(draftKey(quizSessionId)) ?? 'null')
    if (j?.version !== 2 || !Array.isArray(j.entries)) return {}
    const out: Record<number, ResponseValue> = {}
    for (const item of items) {
      const entry = j.entries.find((e: { position: number; identity: string }) => e.position === item.position && e.identity === canonical(answerIdentity(item)))
      if (entry && entry.value !== undefined) out[item.position] = entry.value
    }
    return out
  } catch { return {} }
}

export function saveDraft(storage: StorageLike, quizSessionId: string, entries: Record<number, ResponseEntry>, items: SessionItem[] = []): void {
  try {
    storage.setItem(draftKey(quizSessionId), JSON.stringify({ version: 2, savedAt: Date.now(),
      entries: items.filter(i => entries[i.position]).map(i => ({ position: i.position,
        identity: canonical(answerIdentity(i)), value: entries[i.position].userResponse.value })) }))
  } catch { /* 容量超過時は画面の回答を維持する */ }
}

export function draftConflicts(resume: Map<number, unknown>, draft: Record<number, ResponseValue>): boolean {
  return Object.entries(draft).some(([pos, value]) => resume.has(Number(pos)) && canonical(resume.get(Number(pos))) !== canonical(value))
}

export function clearDraft(storage: StorageLike, quizSessionId: string): void {
  try {
    storage.removeItem(draftKey(quizSessionId))
  } catch {
    /* 無視 */
  }
}

/**
 * 画面に出す回答の初期値。サーバーに保存済みの答え（再開用）に、内容照合・競合確認済みの下書きを重ねる。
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
