import { describe, expect, it } from 'vitest'

import { addDays, addMonths, dayTitle, mondayOf, monthGrid, todayJst, weekdayOf } from './calendarDates'

describe('calendarDates', () => {
  it('曜日は月曜が 0', () => {
    expect(weekdayOf('2026-12-07')).toBe(0)
    expect(weekdayOf('2026-12-13')).toBe(6)
  })
  it('週の月曜・日の足し算・月の足し算', () => {
    expect(mondayOf('2026-12-13')).toBe('2026-12-07')
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(addMonths('2026-12-11', 1)).toBe('2027-01-01')
    expect(addMonths('2026-01-31', -1)).toBe('2025-12-01')
  })
  it('月表示のマスは月曜始まりで週単位', () => {
    expect(monthGrid('2026-12-11')).toEqual({ start: '2026-11-30', end: '2027-01-03' })
    expect(monthGrid('2027-02-15')).toEqual({ start: '2027-02-01', end: '2027-02-28' })
  })
  it('今日は日本時間で決める', () => {
    expect(todayJst(new Date('2026-12-10T15:30:00Z'))).toBe('2026-12-11')
  })
  it('見出し', () => {
    expect(dayTitle('2026-12-11')).toBe('12月11日（金）')
  })
})
