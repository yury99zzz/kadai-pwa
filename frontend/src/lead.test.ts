import { describe, expect, it } from 'vitest'

import type { Assignment, CalendarDay, LatestMaterial, Me } from './api'
import { countParts } from './Countdown'
import { beforeDue, calendarLead, homeLead, materialsLead, nextNotices, quarterLead, roomKey, roomLines } from './lead'
import { navKind } from './motion'

const task = (id: string, due: string | null, x: Partial<Assignment> = {}) =>
  ({ id, title: id, due_at: due && new Date(due).toISOString(), done: false, muted: false, is_past: false, ...x }) as Assignment
const me = (x: Partial<Me> = {}) => ({ notify_24h: true, notify_3h: true, notify_1h: true, quiet_start: 0, quiet_end: 7, ...x }) as Me
const now = new Date('2026-12-24T16:00:00+09:00')
const day = (date: string, classes: object[] = []) => ({ date, classes, deadlines: [], events: [], items: [] }) as unknown as CalendarDay

describe('見出しの文', () => {
  it('今日の締切の数と、次までの時間を出す', () => {
    const l = [task('a', '2026-12-24T23:00:00+09:00'), task('b', '2026-12-24T23:59:00+09:00'), task('c', '2026-12-20T00:00:00+09:00')]
    expect(homeLead('pending', l, now)).toEqual(['今日の締切は2つ。', '次まで7時間0分。'])
  })
  it('今日なければ、次の締切の日時を出す', () => {
    expect(homeLead('pending', [task('a', '2026-12-25T18:00:00+09:00')], now)).toEqual(['今日の締切はなし。', '次は明日 18:00。'])
  })
  it('締切なしと、過ぎたものだけの時', () => {
    expect(homeLead('pending', [task('a', null), task('b', '2026-12-20T00:00:00+09:00')], now)).toEqual(['次の締切はありません。', '過ぎた未提出が1件。'])
  })
  it('休講や教室変更があれば、カレンダーの見出しに出す', () => {
    const d = day('2026-12-24', [{ status: 'cancelled' }, { status: 'normal', room_changed: true }])
    expect(calendarLead('week', [d], '2026-12-24')).toEqual(['今週の締切はなし。', '休講1、教室変更1。'])
  })
})

describe('授業', () => {
  it('日付でも曜日でも、同じコマは同じ鍵になる', () => {
    expect(roomKey('電磁気学(4Q)', '2026-12-24', 2)).toBe(roomKey('電磁気学', '木', 2))
  })
})

describe('授業タブ', () => {
  it('3日以内に資料が増えた授業の数を出す', () => {
    const file = (at: string) => ({ backed_up_at: at }) as LatestMaterial
    expect(materialsLead([file('2026-12-23T09:00:00+09:00'), file('2026-12-01T09:00:00+09:00')], now)).toEqual(['新しい資料があります。', '1つの授業に出ています。'])
    expect(materialsLead([file('2026-12-01T09:00:00+09:00')], now)[0]).toBe('新しい資料はありません。')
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

describe('週のマスとクォーターの見出し', () => {
  it('教室は建物と部屋番号に分け、同じ建物の候補はまとめる', () => {
    expect(roomLines('39号館301')).toEqual(['39号館', '301'])
    expect(roomLines('14号館110 または 14号館111')).toEqual(['14号館', '110か111'])
    expect(roomLines('14号館110 または 24号館105')).toEqual(['14号館', '110か', '24号館', '105'])
    expect(roomLines('体育館')).toEqual(['体育館'])
    expect(roomLines('14号館110 または 体育館')).toEqual(['14号館', '110か', '体育館'])
  })
  it('クォーターの見出しは、読み込む前・授業なしでも2行分の文になる', () => {
    expect(quarterLead(4, 14)).toEqual(['4Qの時間割。', '授業は14コマ。'])
    expect(quarterLead(null, null)).toEqual(['クォーターの時間割。', ''])
    expect(quarterLead(1, 0)).toEqual(['1Qの時間割。', '授業はありません。'])
  })
  it('残り1時間を切ったら「0時間」を出さない', () => {
    expect(countParts(3600_000)).toEqual([['1', '時間'], ['00', '分'], ['00', '秒']])
    expect(countParts(3599_000)).toEqual([['59', '分'], ['59', '秒']])
    expect(countParts(9_000)).toEqual([['0', '分'], ['09', '秒']])
  })
})
