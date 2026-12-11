import { describe, expect, it } from 'vitest'

import { dueParts } from './time'

describe('dueParts', () => {
  it('締切を日本時間の日付・曜日・時刻に分ける', () => {
    // 2026-12-14 14:59 UTC = 12/14(月) 23:59 JST
    expect(dueParts('2026-12-14T14:59:00Z')).toEqual({ date: '12/14', weekday: '月', time: '23:59' })
  })

  it('日付が変わる時刻は翌日の 0:00 台にする（24:00 と出さない）', () => {
    // 2026-12-14 15:00 UTC = 12/15(火) 00:00 JST
    expect(dueParts('2026-12-14T15:00:00Z')).toEqual({ date: '12/15', weekday: '火', time: '00:00' })
  })
})
