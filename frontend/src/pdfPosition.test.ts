import { describe, expect, it } from 'vitest'

import { parsePdfPositions, pdfPositionKey } from './pdfPosition'

describe('pdfPosition', () => {
  it('教科書は名前だけで、ほかは種類・ID・名前で見分ける', () => {
    expect(pdfPositionKey('textbook', '0', 'Unlock 2')).toBe('textbook:Unlock 2')
    expect(pdfPositionKey('material', '7', 'a.pdf')).toBe('material:7:a.pdf')
    expect(pdfPositionKey(null, '7', 'a.pdf')).toBe('unblocked:7:a.pdf')
  })

  it('壊れた保存値と不正なページは捨てる', () => {
    expect(parsePdfPositions(null)).toEqual({})
    expect(parsePdfPositions('{oops')).toEqual({})
    expect(parsePdfPositions('[1,2]')).toEqual({})
    expect(parsePdfPositions('{"a":3,"b":0,"c":1.5,"d":"x"}')).toEqual({ a: 3 })
  })
})
