import type { ResponseValue, SessionItem } from './types'
export type ClassicSession = {
  submission: { id: number; attempt: number; workflow_state: string; end_at?: string | null } | null
  items: SessionItem[]
  responses: Record<number, ResponseValue>
  fingerprint: string
}
export function classicAnswer(item: SessionItem, value: ResponseValue) {
  const kind = item.item.properties?.classic_type
  if (kind === 'multiple_choice_question' || kind === 'true_false_question') return Number(value)
  if (kind === 'multiple_answers_question') return (value as string[]).map(Number)
  if (kind === 'fill_in_multiple_blanks_question' || kind === 'multiple_dropdowns_question') {
    return Object.fromEntries((value as { id: string; value: string | null }[]).filter(b => b.value !== null && b.value !== '').map(b => [b.id, kind === 'multiple_dropdowns_question' ? Number(b.value) : b.value]))
  }
  return value
}
