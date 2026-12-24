import { expect, test } from 'vitest'

import { dayHeading, groupByDay, nextClass, remainingClasses, todayRows } from './agenda'
import type { Assignment, CalendarClass, CalendarDay, CalendarEvent } from './api'

const cls = (period: number, start: string, end: string, status: CalendarClass['status'] = 'normal') =>
  ({ period_no: period, course_id: period, start, end, status }) as CalendarClass
const task = (id: string, due_at: string | null) => ({ id, due_at }) as Assignment
const ev = (id: number, start_time: string | null, end_time: string | null = null) =>
  ({ id, start_time, end_time }) as CalendarEvent

test('終わった授業だけを外し、休講はこれからの分なら残す', () => {
  const day = { classes: [cls(1, '9:00', '10:30'), cls(2, '10:40', '12:10', 'cancelled'), cls(3, '13:00', '14:30')] } as CalendarDay
  expect(remainingClasses(day, 9 * 60).map((c) => c.period_no)).toEqual([1, 2, 3])
  expect(remainingClasses(day, 10 * 60 + 30).map((c) => c.period_no)).toEqual([2, 3])
  expect(remainingClasses(day, 20 * 60)).toEqual([])
})

test('締切を日本時間の日ごとに分け、並びは変えない', () => {
  const groups = groupByDay([
    task('a', '2026-12-22T14:59:00Z'), // 日本時間 12/22 23:59
    task('b', '2026-12-22T15:00:00Z'), // 日本時間 12/23 0:00
    task('c', '2026-12-23T03:00:00Z'),
    task('d', null),
  ])
  expect(groups.map((g) => [g.day, g.items.map((a) => a.id)])).toEqual([
    ['2026-12-22', ['a']],
    ['2026-12-23', ['b', 'c']],
    [null, ['d']],
  ])
})

test('日の見出しは今日・明日と、その先は何日後か（年をまたいでも）', () => {
  expect(dayHeading('2026-12-22', '2026-12-22')).toEqual({ label: '今日 12/22（火）', after: '' })
  expect(dayHeading('2026-12-23', '2026-12-22')).toEqual({ label: '明日 12/23（水）', after: '' })
  expect(dayHeading('2027-01-04', '2026-12-22')).toEqual({ label: '1/4（月）', after: '13日後' })
  expect(dayHeading(null, '2026-12-22')).toEqual({ label: '締切なし', after: '' })
})

test('今日は授業・予定・締切を時刻順の1本に並べ、終日の予定を先頭にする', () => {
  const day = {
    classes: [cls(1, '9:00', '10:30'), cls(3, '13:25', '15:05')],
    items: [ev(1, '16:00'), ev(2, null), ev(3, '8:00', '9:30')],
  } as CalendarDay
  const rows = todayRows(day, [task('noon', '2026-12-22T03:00:00Z'), task('night', '2026-12-22T14:59:00Z')], 11 * 60)
  expect(rows.map((r) => (r.kind === 'class' ? `c${r.item.period_no}` : r.kind === 'event' ? `e${r.item.id}` : r.item.id))).toEqual([
    'e2',
    'noon',
    'c3',
    'e1',
    'night',
  ])
  expect(todayRows(null, [], 0)).toEqual([])
})

test('目立たせる授業は、今か次の1つ。休講は飛ばし、全部終わったらなし', () => {
  const day = { classes: [cls(1, '9:00', '10:30'), cls(2, '10:40', '12:10', 'cancelled'), cls(3, '13:00', '14:30')] } as CalendarDay
  expect(nextClass(day, 9 * 60 + 30)?.period_no).toBe(1)
  expect(nextClass(day, 10 * 60 + 30)?.period_no).toBe(3)
  expect(nextClass(day, 14 * 60 + 30)).toBeUndefined()
  expect(nextClass(null, 9 * 60)).toBeUndefined()
})
