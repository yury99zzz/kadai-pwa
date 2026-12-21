import { expect, test, vi } from 'vitest'

import type { CalendarClass, CalendarDay } from './api'

vi.stubGlobal('__BUILD_TIME__', 'test')
const { remainingClasses } = await import('./pages/TodayCard')

const cls = (period: number, start: string, end: string, status: CalendarClass['status'] = 'normal') =>
  ({ period_no: period, course_id: period, start, end, status }) as CalendarClass

test('終わった授業だけを外し、休講はこれからの分なら残す', () => {
  const day = { classes: [cls(1, '9:00', '10:30'), cls(2, '10:40', '12:10', 'cancelled'), cls(3, '13:00', '14:30')] } as CalendarDay
  expect(remainingClasses(day, 9 * 60).map((c) => c.period_no)).toEqual([1, 2, 3])
  expect(remainingClasses(day, 10 * 60 + 30).map((c) => c.period_no)).toEqual([2, 3])
  expect(remainingClasses(day, 20 * 60)).toEqual([])
})
