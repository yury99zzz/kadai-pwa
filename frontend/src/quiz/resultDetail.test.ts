import { describe, expect, it } from 'vitest'

import { resultDetail, summarizeCorrectAnswers } from './resultDetail'
import type { SessionItem } from './types'

const mk = (slug: string, data: Record<string, unknown>): SessionItem => ({
  position: 1,
  question_number: 1,
  item: { id: '1', item_body: '', interaction_type: { slug }, interaction_data: data as any },
})

describe('summarizeCorrectAnswers', () => {
  it('正答が非表示でも本人の正誤を集計し、結果が欠けた設問は全問正解に含めない', () => {
    const first = mk('choice', {})
    const questions = [first, { ...first, position: 2 }, { ...mk('no-interaction', {}), position: 3 }]
    const result = { position: 1, item_id: '1', score: null, points_possible: null, scored_data: { correct: true } }

    expect(summarizeCorrectAnswers(questions, [result])).toEqual({ correctCount: 1, allCorrect: false })
    expect(summarizeCorrectAnswers(questions, [result, { ...result, position: 2 }])).toEqual({ correctCount: 2, allCorrect: true })
  })
})

describe('resultDetail', () => {
  const choices = [
    { id: 'a', item_body: '<p>一つ目</p>', position: 1 },
    { id: 'b', item_body: '二つ目', position: 2 },
  ]

  it('選択：不正解なら、選んだものと正解の両方を出す', () => {
    const d = resultDetail(mk('choice', { choices }), {
      correct: false,
      value: { a: { result_score: 0, user_responded: true }, b: { result_score: 1, user_responded: false } },
    })
    expect(d).toEqual([{ label: '', mine: '一つ目', correct: '二つ目', ok: false }])
  })

  it('選択：正解なら正解と選んだものが同じ。正解が返らない設定では正解は null', () => {
    const ok = resultDetail(mk('choice', { choices }), { correct: true, value: { b: { result_score: 1, user_responded: true } } })
    expect(ok[0]).toMatchObject({ mine: '二つ目', correct: '二つ目', ok: true })
    const hidden = resultDetail(mk('choice', { choices }), { correct: false, value: { a: { result_score: 0, user_responded: true } } })
    expect(hidden[0]).toMatchObject({ mine: '一つ目', correct: null, ok: false })
  })

  it('複数選択は「、」でつなぐ', () => {
    const d = resultDetail(mk('multi-answer', { choices }), {
      value: { a: { user_responded: true }, b: { user_responded: true } },
    })
    expect(d[0].mine).toBe('一つ目、二つ目')
  })

  it('数値：回答と正解の値', () => {
    const d = resultDetail(mk('numeric', {}), { correct: false, value: { user_response: '3', correct_answer: '4', result_score: 0, type: 'exactResponse' } })
    expect(d).toEqual([{ label: '', mine: '3', correct: '4', ok: false }])
  })

  it('穴埋め：空欄ごとに出す', () => {
    const blanks = [
      { id: 'b1', answer_type: 'dropdown', choices: [{ id: 'x', item_body: '垂直応力' }, { id: 'y', item_body: 'せん断応力' }] },
      { id: 'b2', answer_type: 'dropdown', choices: [{ id: 'p', item_body: 'A' }, { id: 'q', item_body: 'F' }] },
    ]
    const d = resultDetail(mk('rich-fill-blank', { blanks }), {
      correct: false,
      value: {
        b1: { correct: true, value: { y: { result_score: 1, user_responded: true } } },
        b2: { correct: false, value: { p: { result_score: 0, user_responded: true }, q: { result_score: 1, user_responded: false } } },
      },
    })
    expect(d).toEqual([
      { label: '空欄1', mine: 'せん断応力', correct: 'せん断応力', ok: true },
      { label: '空欄2', mine: 'A', correct: 'F', ok: false },
    ])
  })

  it('記述など分からない形・空は何も出さない（例外にしない）', () => {
    expect(resultDetail(mk('essay', {}), { value: '<p>x</p>' })).toEqual([])
    expect(resultDetail(mk('choice', { choices }), null)).toEqual([])
    expect(resultDetail(mk('choice', { choices }), { value: 5 })).toEqual([])
  })
})
