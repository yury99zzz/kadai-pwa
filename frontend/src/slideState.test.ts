import { describe, expect, it } from 'vitest'

import { clampPage, emptySlideState, isSlideFileName, parseSlideState, pickDeck, setSlidePage } from './slideState'

describe('slideState', () => {
  it('壊れた保存値は空に戻す', () => {
    expect(parseSlideState(null)).toEqual(emptySlideState)
    expect(parseSlideState('{oops')).toEqual(emptySlideState)
    expect(parseSlideState('{"open":true,"deck":{"courseId":"x"}}')).toEqual(emptySlideState)
  })

  it('資料がなければ開いた状態にならない', () => {
    expect(parseSlideState('{"open":true,"deck":null}').open).toBe(false)
  })

  it('保存した値をそのまま読み戻す（ページは資料ごと）', () => {
    let s = pickDeck(emptySlideState, { courseId: 1, fileId: 7, name: 'a.pptx' })
    s = setSlidePage(s, 7, 5)
    s = setSlidePage(s, 8, 2)
    expect(parseSlideState(JSON.stringify(s))).toEqual(s)
    expect(s.pages).toEqual({ '7': 5, '8': 2 })
  })

  it('不正なページ番号は捨てる', () => {
    const s = parseSlideState('{"deck":null,"pages":{"7":0,"8":2.5,"9":3}}')
    expect(s.pages).toEqual({ '9': 3 })
  })

  it('枚数が減っても範囲に収める', () => {
    expect(clampPage(undefined, 10)).toBe(1)
    expect(clampPage(30, 10)).toBe(10)
    expect(clampPage(0, 10)).toBe(1)
    expect(clampPage(4, 10)).toBe(4)
  })

  it('同じページなら状態を作り直さない', () => {
    const s = setSlidePage(emptySlideState, 7, 3)
    expect(setSlidePage(s, 7, 3)).toBe(s)
  })

  it('パワーポイントだけ見分ける', () => {
    expect(isSlideFileName('05 L8 Stars and Planet P3 & P4 2026Q4 Uploaded.pptx')).toBe(true)
    expect(isSlideFileName('x.PPT')).toBe(true)
    expect(isSlideFileName('x.pdf')).toBe(false)
  })
})
