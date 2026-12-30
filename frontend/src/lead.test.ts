import { describe, expect, it } from 'vitest'

import type { Assignment, Me } from './api'
import { beforeDue, nextNotices, roomKey, roomLines } from './lead'
import { navKind } from './motion'

const task = (id: string, due: string | null, x: Partial<Assignment> = {}) =>
  ({ id, title: id, due_at: due && new Date(due).toISOString(), done: false, muted: false, is_past: false, ...x }) as Assignment
const me = (x: Partial<Me> = {}) => ({ notify_24h: true, notify_3h: true, notify_1h: true, quiet_start: 0, quiet_end: 7, ...x }) as Me
const now = new Date('2026-12-24T16:00:00+09:00')

describe('授業', () => {
  it('日付でも曜日でも、同じコマは同じ鍵になる', () => {
    expect(roomKey('電磁気学(4Q)', '2026-12-24', 2)).toBe(roomKey('電磁気学', '木', 2))
  })
})

describe('次に届く通知', () => {
  const at = (l: ReturnType<typeof nextNotices>) => l.map((n) => [n.hours, n.at.toISOString()])
  const utc = (s: string) => new Date(s).toISOString()
  it('過ぎた段階は出さず、近い順に並べる', () => {
    expect(at(nextNotices([task('a', '2026-12-24T23:00:00+09:00')], me(), now))).toEqual([
      [3, utc('2026-12-24T20:00:00+09:00')],
      [1, utc('2026-12-24T22:00:00+09:00')],
    ])
  })
  it('深夜に当たる分は朝まで待つ。同じ時刻に重なったら締切に近いほうだけ', () => {
    // 締切 7:30 → 3時間前の 4:30 も 1時間前の 6:30 も、7:00 にまとまる
    expect(at(nextNotices([task('a', '2026-12-25T07:30:00+09:00')], me({ notify_24h: false }), now))).toEqual([[1, utc('2026-12-25T07:00:00+09:00')]])
  })
  it('深夜に待った分は、実際に届く時刻から締切までを言う', () => {
    const text = (due: string) => nextNotices([task('a', due)], me({ notify_24h: false }), now).map(beforeDue)
    expect(text('2026-12-25T09:00:00+09:00')).toEqual(['締切の2時間前', '締切の1時間前'])
    expect(text('2026-12-25T07:30:00+09:00')).toEqual(['締切の30分前'])
    expect(text('2026-12-25T18:00:00+09:00')).toEqual(['締切の3時間前', '締切の1時間前'])
  })
  it('待つと間に合わない分は、深夜でも送る', () => {
    expect(at(nextNotices([task('a', '2026-12-25T05:00:00+09:00')], me({ notify_24h: false, notify_3h: false }), now))).toEqual([[1, utc('2026-12-25T04:00:00+09:00')]])
  })
  it('日をまたぐ深夜の設定', () => {
    expect(at(nextNotices([task('a', '2026-12-26T00:30:00+09:00')], me({ quiet_start: 23, quiet_end: 6, notify_24h: false, notify_3h: false }), now))).toEqual([
      [1, utc('2026-12-25T23:30:00+09:00')],
    ])
  })
  it('提出済み・ミュート・締切なしは出さない', () => {
    const d = '2026-12-25T18:00:00+09:00'
    expect(nextNotices([task('a', d, { done: true }), task('b', d, { muted: true }), task('c', null)], me(), now)).toEqual([])
  })
})

describe('画面の移り方', () => {
  it.each([
    ['/', '/calendar', 'PUSH', 'tab'],
    ['/', '/a/x', 'PUSH', 'open'],
    ['/a/x', '/', 'POP', 'close'],
    ['/a/x', '/calendar', 'PUSH', 'tab'],
    ['/calendar', '/a/x', 'PUSH', 'open'],
    ['/a/x', '/calendar', 'POP', 'close'],
    ['/settings/notify', '/menu', 'PUSH', 'close'],
    ['/a/x', '/a/x/take', 'PUSH', 'open'],
    ['/a/x/take', '/a/x', 'POP', 'close'],
    ['/calendar', '/calendar', 'REPLACE', 'same'],
    ['/calendar', '/', 'POP', 'tab'],
  ])('%s → %s（%s）は %s', (a, b, t, k) => expect(navKind(a, b, t)).toBe(k))
})

describe('週のマス', () => {
  it('教室は建物と部屋番号に分け、同じ建物の候補はまとめる', () => {
    expect(roomLines('39号館301')).toEqual(['39号館', '301'])
    expect(roomLines('14号館110 または 14号館111')).toEqual(['14号館', '110か111'])
    expect(roomLines('14号館110 または 24号館105')).toEqual(['14号館', '110か', '24号館', '105'])
    expect(roomLines('体育館')).toEqual(['体育館'])
    expect(roomLines('14号館110 または 体育館')).toEqual(['14号館', '110か', '体育館'])
  })
})
