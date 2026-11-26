import { describe, expect, it } from 'vitest'

import { adminExtendSummary, expiryNote, isExpiringSoon, lastExtendedText, userExtendSummary } from './tokenExtend'

const NOW = new Date('2026-11-26T12:00:00Z')
const days = (n: number) => new Date(NOW.getTime() + n * 86_400_000).toISOString()

const link = (over: Partial<Parameters<typeof expiryNote>[0]> = {}) => ({
  auto_extend: true,
  expires_at: days(20),
  last_extended_at: null,
  extend_state: null,
  ...over,
})

describe('isExpiringSoon', () => {
  it('残り7日未満が近い。切れていても近い扱い', () => {
    expect(isExpiringSoon(days(6.9), NOW)).toBe(true)
    expect(isExpiringSoon(days(7), NOW)).toBe(false)
    expect(isExpiringSoon(days(20), NOW)).toBe(false)
    expect(isExpiringSoon(days(-1), NOW)).toBe(true)
  })
})

describe('expiryNote', () => {
  it('期限が読めていなければ何も出さない', () => {
    expect(expiryNote(link({ expires_at: null }), NOW)).toBeNull()
  })

  it('延長がオンで正常なら赤くせず、貼り直しは要らないと出す', () => {
    const n = expiryNote(link(), NOW)!
    expect(n.tone).toBe('muted')
    expect(n.text).toContain('あと20日')
    expect(n.text).toContain('貼り直しは要りません')
    expect(n.text).not.toContain('通知でお知らせ')
  })

  it('延長がオンで期限が近くても（まだ延びていない）赤くしない', () => {
    const n = expiryNote(link({ expires_at: days(5) }), NOW)!
    expect(n.tone).toBe('muted')
    expect(n.text).toContain('まもなく自動で延ばします')
  })

  it('延長がオフなら従来どおり。近ければ赤で貼り直しを案内する', () => {
    const far = expiryNote(link({ auto_extend: false }), NOW)!
    expect(far.tone).toBe('muted')
    expect(far.text).toContain('自動延長はオフ')
    const soon = expiryNote(link({ auto_extend: false, expires_at: days(3) }), NOW)!
    expect(soon.tone).toBe('error')
    expect(soon.text).toContain('トークンを発行し直して貼り付けて')
  })

  it('更新できないと分かったら赤にして貼り直しを案内する（期限が遠くても）', () => {
    const n = expiryNote(link({ extend_state: 'denied' }), NOW)!
    expect(n.tone).toBe('error')
    expect(n.text).toContain('自動で延ばせませんでした')
    expect(n.text).toContain('トークンを発行し直して貼り付けて')
  })

  it('一時的な失敗は赤にしない（自動でやり直す）', () => {
    const n = expiryNote(link({ extend_state: 'error', expires_at: days(3) }), NOW)!
    expect(n.tone).toBe('muted')
    expect(n.text).toContain('自動でやり直します')
  })

  it('トークンらしい文字列を含まない', () => {
    for (const state of [null, 'denied', 'error']) {
      for (const on of [true, false]) {
        const n = expiryNote(link({ extend_state: state, auto_extend: on }), NOW)!
        expect(n.text).not.toMatch(/\d{4,}~/)
      }
    }
  })
})

describe('lastExtendedText', () => {
  it('延ばしたことがなければ null', () => {
    expect(lastExtendedText({ last_extended_at: null })).toBeNull()
    expect(lastExtendedText({ last_extended_at: days(-1) })).toContain('最後に延ばした日：')
  })
})

describe('adminExtendSummary', () => {
  it('止め弁がオフなら全員分が止まっていると出す', () => {
    const s = adminExtendSummary({ enabled: false, lastExtendedAt: null, state: null })
    expect(s.text).toContain('全員分が止まっています')
  })

  it('オンで、まだ延ばしていない／延ばした', () => {
    expect(adminExtendSummary({ enabled: true, lastExtendedAt: null, state: null }).text).toBe('オン・まだ延ばしていません')
    expect(adminExtendSummary({ enabled: true, lastExtendedAt: days(-1), state: null }).text).toContain('最後に延ばした日')
  })

  it('運用者のトークンで更新できない時は赤で差し替えを案内する', () => {
    const s = adminExtendSummary({ enabled: true, lastExtendedAt: null, state: 'denied' })
    expect(s.tone).toBe('error')
    expect(s.text).toContain('.envを差し替えてください')
    expect(adminExtendSummary({ enabled: true, lastExtendedAt: null, state: 'error' }).tone).toBe('muted')
  })
})

describe('userExtendSummary', () => {
  const u = (over: Partial<Parameters<typeof userExtendSummary>[0]> = {}) => ({
    canvas_auto_extend: true,
    canvas_last_extended_at: null,
    canvas_extend_state: null,
    ...over,
  })

  it('オフ・正常・更新できない（バッジ）・一時的な失敗', () => {
    expect(userExtendSummary(u({ canvas_auto_extend: false }))).toEqual({ badge: null, text: '自動延長：オフ' })
    expect(userExtendSummary(u())).toEqual({ badge: null, text: '自動延長：オン' })
    const denied = userExtendSummary(u({ canvas_extend_state: 'denied' }))
    expect(denied.badge).toBe('自動延長ができません')
    expect(userExtendSummary(u({ canvas_extend_state: 'error' })).badge).toBeNull()
  })

  it('最後に延ばした日を添える', () => {
    expect(userExtendSummary(u({ canvas_last_extended_at: days(-2) })).text).toContain('最後に延ばした日')
  })
})
