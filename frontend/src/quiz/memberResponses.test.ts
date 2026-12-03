import { describe, expect, it } from 'vitest'
import { correctMark, longNote, questionTitle, scoreText } from './memberResponses'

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
