import { describe, expect, it } from 'vitest'
import { correctMark, hintsFor, longNote, questionTitle, scoreMismatchNote, scoreText, type ResponseSummary } from './memberResponses'

describe('member responses formatting', () => {
  it('formats scores', () => {
    expect(scoreText(8, 10)).toBe('8 / 10 点')
    expect(scoreText(7.5, 10)).toBe('7.5 / 10 点')
    expect(scoreText(3, null)).toBe('3 点')
    expect(scoreText(null, 10)).toBe('得点不明')
  })
  it('marks correctness only when confirmed', () => {
    expect(correctMark(true)).toBe('✓ 正解')
    expect(correctMark(false)).toBe('✗ 不正解')
    expect(correctMark(null)).toBe('')
  })
  it('titles questions and notes long answers', () => {
    expect(questionTitle({ body: '', label: '' }, 0)).toBe('問題 1')
    expect(questionTitle({ body: 'Q', label: '空欄1' }, 0)).toBe('Q（空欄1）')
    expect(longNote({ long_count: 0, answers: [] })).toBe('')
    expect(longNote({ long_count: 2, answers: [] })).toContain('集計していません')
    expect(longNote({ long_count: 1, answers: [{ text: 'a', count: 1, percent: 50, correct: null }] })).toContain('ほか 1 人')
  })
})

const summary = (): ResponseSummary => ({ respondents: 4, checked_at: null, questions: [
  { id: '1', label: '', slug: 'essay', body: 'Q1', answered: 4, long_count: 0, correct_known: true,
    answers: [{ text: 'A', count: 3, percent: 75, correct: false }, { text: 'B', count: 1, percent: 25, correct: true }] },
  { id: '2', label: '空欄 a', slug: 'fill-blank', body: 'Q2', answered: 4, long_count: 0, correct_known: false,
    answers: [{ text: 'x', count: 2, percent: 50, correct: null }, { text: 'y', count: 2, percent: 50, correct: null }] },
  { id: '3', label: '', slug: 'essay', body: 'Q3', answered: 2, long_count: 2, correct_known: false, answers: [] },
] })

describe('hintsFor', () => {
  it('shows the correct answer even when it is the minority', () => {
    expect(hintsFor(summary(), '1')).toEqual([{ label: '', kind: 'correct', title: '正解', text: 'B', detail: '1人が回答' }])
  })
  it('falls back to the majority and says it is unconfirmed', () => {
    const [h] = hintsFor(summary(), '2')
    expect(h).toMatchObject({ label: '空欄 a', kind: 'majority', text: 'x' })
    expect(h.detail).toContain('4人中2人（50%）') ; expect(h.detail).toContain('同数') ; expect(h.detail).toContain('未確認')
  })
  it('shows nothing without data, unknown questions, or only long answers', () => {
    expect(hintsFor(null, '1')).toEqual([])
    expect(hintsFor(summary(), '99')).toEqual([])
    expect(hintsFor(summary(), '3')).toEqual([])
  })
})

describe('scoreMismatchNote', () => {
  const t = { correct: true as boolean | null }, f = { correct: false as boolean | null }, n = { correct: null as boolean | null }
  it('全問正解なのに満点でない／正解があるのに0点の時だけ注釈を出す', () => {
    expect(scoreMismatchNote(0, 10, [t, t, f])).not.toBe('')
    expect(scoreMismatchNote(8, 10, [t, t, t])).not.toBe('')
  })
  it('配点が分からず食い違いと言えない時や、得点が不明な時は出さない', () => {
    expect(scoreMismatchNote(10, 10, [t, t, t])).toBe('')
    expect(scoreMismatchNote(6, 10, [t, t, f])).toBe('')
    expect(scoreMismatchNote(0, 10, [f, n])).toBe('')
    expect(scoreMismatchNote(null, 10, [t])).toBe('')
    expect(scoreMismatchNote(5, null, [t])).toBe('')
  })
})
