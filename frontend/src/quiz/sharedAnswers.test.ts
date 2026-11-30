import { describe, expect, it } from 'vitest'
import { answerIdentity, findSharedAnswer, sharedEntries, type SharedAnswers } from './sharedAnswers'
import type { SessionItem } from './types'

const question = (): SessionItem => ({ position: 1, question_number: 1, item: {
  id: 'q1', item_body: 'Choose', interaction_type: { slug: 'choice' },
  interaction_data: { choices: [{ id: 'a', item_body: 'A' }, { id: 'b', item_body: 'B' }] },
} })
const catalog = (): SharedAnswers => ({ all_correct_detected: true, conflicts: 0, checked_at: '2026-12-01T00:00:00Z',
  answers: [{ identity: answerIdentity(question().item), response: 'b', lines: [{ label: '', answers: ['B'] }] }],
})

describe('shared answer matching', () => {
  it('matches shuffled choices and changed positions by content and identity', () => {
    const q = question()
    q.position = 7
    ;(q.item.interaction_data.choices as { id: string; item_body: string }[]).reverse()
    expect(findSharedAnswer(q.item, catalog())?.response).toBe('b')
    expect(sharedEntries([q], catalog())?.[0]).toMatchObject({ position: 7, itemId: 'q1', userResponse: { value: 'b' } })
  })
  it('rejects different questions, missing answers, partial credit and conflicting results', () => {
    const q = question()
    q.item.item_body = 'Different'
    expect(sharedEntries([q], catalog())).toBeNull()
    expect(sharedEntries([question(), q], catalog())).toBeNull()
    expect(sharedEntries([question()], { ...catalog(), conflicts: 1 })).toBeNull()
    expect(sharedEntries([question()], { ...catalog(), all_correct_detected: false })).toBeNull()
    const partial = catalog()
    partial.answers[0].response = null
    expect(sharedEntries([question()], partial)).toBeNull()
  })
  it('does not require an answer for instructions but does require at least one question', () => {
    const info = question()
    info.item.interaction_type.slug = 'no-interaction'
    expect(sharedEntries([info], catalog())).toBeNull()
    expect(sharedEntries([info, question()], catalog())).toHaveLength(1)
  })
})
