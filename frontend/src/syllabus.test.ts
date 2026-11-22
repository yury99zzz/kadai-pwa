import { describe, expect, it } from 'vitest'

import { compactSlots, shortDept, splitSnippet } from './pages/SyllabusPage'

describe('compactSlots', () => {
  it('同じQの時間割をまとめる', () => {
    expect(
      compactSlots('第２クォーター 火曜日 １時限 / 第２クォーター 火曜日 ２時限 / 第２クォーター 金曜日 １時限', '第２クォーター'),
    ).toBe('2Q 火1・火2・金1')
  })

  it('Q が違えば分ける', () => {
    expect(compactSlots('第３クォーター 月曜日 １時限 / 第４クォーター 月曜日 １時限', '')).toBe('3Q 月1 ／ 4Q 月1')
  })

  it('前学期・後学期・通年', () => {
    expect(compactSlots('前学期 月曜日 １時限', '前学期')).toBe('前学期 月1')
  })

  it('読めなければ原文、無ければ学期', () => {
    expect(compactSlots('集中', '前学期集中')).toBe('集中')
    expect(compactSlots('', '前学期集中')).toBe('前学期集中')
  })
})

describe('shortDept', () => {
  it('学部名を省く', () => {
    expect(shortDept('生産工学部 土木工学科')).toBe('土木工学科')
    expect(shortDept('大学院生産工学研究科 生産工学系科目')).toBe('大学院生産工学研究科 生産工学系科目')
  })
})

describe('splitSnippet', () => {
  it('【】を強調に分ける', () => {
    expect(splitSnippet('a【b】c')).toEqual([
      { text: 'a', hit: false },
      { text: 'b', hit: true },
      { text: 'c', hit: false },
    ])
  })
})
