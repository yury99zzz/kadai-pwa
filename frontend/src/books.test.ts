import { describe, expect, it } from 'vitest'
import { legacyBookId, paper, resolveBook, validSpan, type BookMeta } from './books'

describe('local textbooks', () => {
  it('旧リンクの書名から端末版と配信版で共通の教材IDを取得する', () => {
    const catalog = [
      { name: 'やさしい基礎生物学 第03回', template_id: 303, lesson: 3 },
      { name: '理工系学生のための基礎英語Ⅰ（Fundamental Science in English I）', template_id: 400 },
    ]
    expect(legacyBookId(catalog[1].name, catalog)).toBe(400)
    expect(legacyBookId('やさしい基礎生物学 第3回（11月30日）', catalog)).toBe(303)
    expect(legacyBookId('理工系学生のための基礎英語Ⅰ.pdf', [])).toBe(400)
    expect(legacyBookId('Unlock 2 Reading & Writing', [])).toBe(200)
    expect(legacyBookId('未知の書名', catalog)).toBeUndefined()
  })

  it('uses physical pages, labels, then piecewise corrections in both directions', () => {
    expect(paper(10, null, {})).toBe('10')
    const labels = Array.from({ length: 20 }, (_, i) => String(i + 60))
    const anchors = { 14: 10, 18: 16 }
    const mapped = labels.map((_, i) => paper(i + 1, labels, anchors))
    expect(mapped[0]).toBe('60')
    expect(mapped[13]).toBe('10')
    expect(mapped[16]).toBe('13')
    expect(mapped.lastIndexOf('17') + 1).toBe(19)
    expect(mapped).not.toContain('14')
  })
  it('uses an individual file first and falls back to an inclusive range', () => {
    const full: BookMeta = { id: 300, pages: 50, ranges: { 303: [14, 20] }, size: 3, cover: '', anchors: {}, version: '1' }
    expect(resolveBook([full], 303)).toMatchObject({ offset: 13, count: 7 })
    expect(resolveBook([full], 304)).toBeNull()
    expect(resolveBook([full, { ...full, id: 303, pages: 2 }], 303)).toMatchObject({ offset: 0, count: 2 })
    expect(validSpan([1, 51], 50)).toBe(false)
    expect(validSpan([9, 8], 50)).toBe(false)
  })
})
