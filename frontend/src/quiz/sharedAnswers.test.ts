import { describe, expect, it } from 'vitest'
import { answerIdentity, completeItems, displayAnswers, findSharedAnswer, retainMatchingEntries, sharedEntries, submissionFingerprint, type SharedAnswers } from './sharedAnswers'
import type { SessionItem } from './types'

const question = (): SessionItem => ({ position: 1, question_number: 1, item: {
  id: 'q1', item_body: 'Choose', interaction_type: { slug: 'choice' },
  interaction_data: { choices: [{ id: 'a', item_body: 'A' }, { id: 'b', item_body: 'B' }] },
} })
const catalog = (): SharedAnswers => ({ all_correct_detected: true, conflicts: 0, checked_at: '2026-12-01T00:00:00Z',
  answers: [{ identity: answerIdentity(question()), response: 'b', lines: [{ label: '', answers: ['B'] }] }],
})

describe('shared answer matching', () => {
  it('matches image signature changes but rejects different files, content parameters and conflicting verified answers', () => {
    const source = question()
    source.item.item_body = '<img src="https://a.cloudfront.net/file1?Signature=old&amp;Expires=1&amp;version=2">'
    const target = structuredClone(source)
    target.item.item_body = target.item.item_body.replace('old', 'new').replace('Expires=1', 'Expires=2')
    const shared = catalog()
    shared.answers[0].identity = answerIdentity(source)
    expect(findSharedAnswer(target, shared)?.response).toBe('b')
    const conflict = structuredClone(shared.answers[0])
    conflict.response = 'a'
    shared.answers.push(conflict)
    expect(findSharedAnswer(target, shared)).toBeUndefined()
    shared.answers.pop()
    for (const body of [target.item.item_body.replace('file1', 'file2'), target.item.item_body.replace('version=2', 'version=3')]) {
      expect(findSharedAnswer({ ...target, item: { ...target.item, item_body: body } }, shared)).toBeUndefined()
    }
  })
  it('ignores the per-user inst-fs token for the same file only', () => {
    const img = (file: string, token: string) =>
      `<img src="https://inst-fs-sin-prod.inscloudgate.net/files/${file}/image-3.png?token=${token}" data-old-link="/courses/1/files/2/preview">`
    const file = '8c1c22a5-7ca4-4ae9-9435-27e7283fe7be'
    const source = question()
    source.item.item_body = img(file, 'aaa')
    const shared = catalog()
    shared.answers[0].identity = answerIdentity(source)
    const target = question()
    target.item.item_body = img(file, 'bbb')
    expect(findSharedAnswer(target, shared)?.response).toBe('b')
    target.item.item_body = img('9d1c22a5-7ca4-4ae9-9435-27e7283fe7be', 'bbb')
    expect(findSharedAnswer(target, shared)).toBeUndefined()
    target.item.item_body = img(file, 'bbb').replace('inscloudgate.net', 'example.net')
    expect(findSharedAnswer(target, shared)).toBeUndefined()
  })
  it('collapses only display duplicates with the same original image, without changing submission matching', () => {
    const first = catalog().answers[0]
    first.identity.body = '<p>Question</p><img src="https://example.org/a?token=1" data-old-link="/courses/1/files/2/preview">'
    const other = structuredClone(first)
    other.identity.body = other.identity.body.replace('token=1', 'token=2')
    expect(displayAnswers([first, other])).toEqual([first])
    const q = question()
    q.item.item_body = other.identity.body
    expect(findSharedAnswer(q, { ...catalog(), answers: [first] })).toBeUndefined()
    for (const change of [
      (a: typeof first) => { a.identity.body = a.identity.body.replace('files/2', 'files/3') },
      (a: typeof first) => { a.identity.body = a.identity.body.replace('Question', 'Different') },
      (a: typeof first) => { a.identity.context.stimulus = { body: 'Different figure' } },
      (a: typeof first) => { a.lines[0].answers = ['A']; a.response = 'a' },
      (a: typeof first) => { a.response = null },
    ]) {
      const changed = structuredClone(other)
      change(changed)
      expect(displayAnswers([first, changed])).toHaveLength(2)
    }
    expect([first, other]).toHaveLength(2)
  })
  it('matches shuffled choices and changed positions by content and identity', () => {
    const q = question()
    q.position = 7
    ;(q.item.interaction_data.choices as { id: string; item_body: string }[]).reverse()
    expect(findSharedAnswer(q, catalog())?.response).toBe('b')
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
  it('rejects changed stimulus even when item ids and choices match', () => {
    const source = { ...question(), stimulus: { body: '10,20' } }
    const target = { ...question(), stimulus: { body: '5,10' } }
    const shared = catalog()
    shared.answers[0].identity = answerIdentity(source)
    expect(sharedEntries([target], shared)).toBeNull()
  })
  it('requires known total count and all unique positions', () => {
    expect(completeItems([question()], { id: 's', status: 'in_progress', quiz: { quiz_entries_count: 2 } })).toBe(false)
    expect(completeItems([question()], { id: 's', status: 'in_progress' })).toBe(false)
    expect(completeItems([question()], { id: 's', status: 'in_progress', quiz: { quiz_entries_count: 1 } })).toBe(true)
  })
  it('changes the confirmation fingerprint when answers or question context changes', () => {
    const q = question(), entries = sharedEntries([q], catalog())!
    const before = submissionFingerprint([q], entries)
    q.stimulus = { body: 'Changed' }
    expect(submissionFingerprint([q], entries)).not.toBe(before)
  })
  it('drops old manual answers when reloading reveals a different question at the same position', () => {
    const q = question(), entry = sharedEntries([q], catalog())![0]
    expect(retainMatchingEntries([q], [q], { 1: entry })).toEqual({ 1: entry })
    const changed = { ...q, stimulus: { body: 'changed' } }
    expect(retainMatchingEntries([q], [changed], { 1: entry })).toEqual({})
  })
})

describe('先生が途中で直した問題の一覧', () => {
  it('空欄の番号と正答が同じなら、新しい方だけを出す。正答が違えば両方出す', () => {
    const make = (id: string, answer: string) => ({ identity: { ...answerIdentity(question()), id, body: `本文${id}`, slug: 'rich-fill-blank', choices: [],
      blanks: [['11111111-1111-4111-8111-11111111111a', 'openEntry', []]] as [string, string, string[][]][] }, response: null, lines: [{ label: '空欄1', answers: [answer] }] })
    expect(displayAnswers([make('501', 'x'), make('502', 'x')]).map((a) => a.identity.id)).toEqual(['502'])
    expect(displayAnswers([make('501', 'x'), make('502', 'y')])).toHaveLength(2)
  })
})
