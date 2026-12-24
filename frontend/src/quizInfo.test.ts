import { describe, expect, it } from 'vitest'

import type { QuizInfo } from './api'
import { attemptsText, factSpan, formatSeconds, infoRows, unavailableText, usedUp, warnings } from './quizInfo'

const base: QuizInfo = {
  kind: 'new',
  available: true,
  reason: null,
  unlock_at: null,
  lock_at: null,
  due_at: null,
  status: null,
  quiz_type: 'graded_quiz',
  points_possible: null,
  question_count: 3,
  attempts: { unlimited: false, max: 3, completed: 1, remaining: 2, cooling_seconds: null },
  time_limit_seconds: null,
  allow_backtracking: true,
  one_at_a_time: false,
  access_code_required: false,
  ip_restricted: false,
  multiple_session_detection: false,
}
const with_ = (over: Partial<QuizInfo>): QuizInfo => ({ ...base, ...over })

describe('formatSeconds', () => {
  it('分・時間にする', () => {
    expect(formatSeconds(1800)).toBe('30分')
    expect(formatSeconds(3600)).toBe('1時間')
    expect(formatSeconds(5400)).toBe('1時間30分')
    expect(formatSeconds(90)).toBe('1分30秒')
  })
})

describe('attemptsText', () => {
  it('1回のみ・使い切り・残り回数・無制限', () => {
    expect(attemptsText({ unlimited: false, max: 1, completed: 0, remaining: 1, cooling_seconds: null })).toBe('1回のみ')
    expect(attemptsText({ unlimited: false, max: 1, completed: 1, remaining: 0, cooling_seconds: null })).toBe('1回のみ（使用済み）')
    expect(attemptsText(base.attempts)).toBe('あと2回（全3回・1回受験済み）')
    expect(attemptsText({ unlimited: true, max: null, completed: 2, remaining: null, cooling_seconds: null })).toBe('回数制限なし（2回受験済み）')
    expect(attemptsText(null)).toBe('不明')
  })
})

describe('usedUp', () => {
  const none = { unlimited: false, max: 1, completed: 1, remaining: 0, cooling_seconds: null }
  it('残り0回なら使い切り。最後の1回を受けている途中は、使い切りにしない', () => {
    expect(usedUp(with_({ kind: 'classic', status: 'complete', attempts: none }))).toBe(true)
    expect(usedUp(with_({ status: 'graded', attempts: none }))).toBe(true)
    expect(usedUp(with_({ kind: 'classic', status: 'untaken', attempts: none }))).toBe(false)
    expect(warnings(with_({ kind: 'classic', status: 'untaken', attempts: none }))).toEqual([])
    expect(usedUp(base)).toBe(false)
    expect(usedUp(with_({ attempts: { unlimited: true, max: null, completed: 2, remaining: null, cooling_seconds: null } }))).toBe(false)
  })
})

describe('factSpan', () => {
  it('短い値は1列、長い値は列をまたぐ', () => {
    expect(['1回のみ', '回数制限なし', '全問を1画面で表示', 'あと2回（全3回・1回受験済み）'].map(factSpan)).toEqual([1, 1, 2, 3])
  })
})

describe('infoRows', () => {
  it('分かる項目だけを出す', () => {
    const rows = infoRows(base)
    expect(rows.map((r) => r.label)).toEqual(['受験回数', '制限時間', '問題数', '出題'])
    expect(rows.find((r) => r.label === '制限時間')?.value).toBe('なし')
    expect(infoRows(with_({ question_count: null, one_at_a_time: null })).map((r) => r.label)).toEqual(['受験回数', '制限時間'])
  })

  it('1問ずつで戻れない・待機時間・配点', () => {
    const rows = infoRows(
      with_({
        one_at_a_time: true,
        allow_backtracking: false,
        points_possible: 10,
        time_limit_seconds: 1800,
        attempts: { unlimited: false, max: 3, completed: 1, remaining: 2, cooling_seconds: 600 },
      }),
    )
    expect(rows.find((r) => r.label === '出題')?.value).toContain('戻れません')
    expect(rows.find((r) => r.label === '制限時間')?.value).toBe('30分')
    expect(rows.find((r) => r.label === '再受験まで')?.value).toBe('10分あける')
    expect(rows.find((r) => r.label === '配点')?.value).toBe('10点')
  })
})

describe('warnings', () => {
  it('1回のみ・残り1回は強く警告する', () => {
    const one = warnings(with_({ attempts: { unlimited: false, max: 1, completed: 0, remaining: 1, cooling_seconds: null } }))
    expect(one.some((w) => w.level === 'danger' && w.text.includes('1回しか'))).toBe(true)
    const last = warnings(with_({ attempts: { unlimited: false, max: 3, completed: 2, remaining: 1, cooling_seconds: null } }))
    expect(last.some((w) => w.level === 'danger')).toBe(true)
  })

  it('使い切りは警告ではなく案内。無制限・複数回は警告しない', () => {
    const used = warnings(with_({ attempts: { unlimited: false, max: 1, completed: 1, remaining: 0, cooling_seconds: null } }))
    expect(used.map((w) => w.level)).toEqual(['info'])
    expect(warnings(base)).toEqual([])
    expect(warnings(with_({ attempts: { unlimited: true, max: null, completed: 0, remaining: null, cooling_seconds: null } }))).toEqual([])
  })

  it('戻れない・制限時間・アクセスコード・IP制限・複数セッション検出', () => {
    const w = warnings(
      with_({
        one_at_a_time: true,
        allow_backtracking: false,
        time_limit_seconds: 600,
        access_code_required: true,
        ip_restricted: true,
        multiple_session_detection: true,
      }),
    )
    const text = w.map((x) => x.text).join('\n')
    expect(text).toContain('戻れません')
    expect(text).toContain('10分')
    expect(text).toContain('アクセスコード')
    expect(text).toContain('IPアドレス')
    expect(text).toContain('複数の端末')
  })

  it('IP制限は有無だけで、許可されているかは言わない', () => {
    const text = warnings(with_({ ip_restricted: true })).map((x) => x.text).join('')
    expect(text).not.toMatch(/許可されています|認証されました|このIPは/)
  })
})

describe('unavailableText', () => {
  it('理由ごとの案内', () => {
    const u = (reason: QuizInfo['reason']) => unavailableText(with_({ available: false, reason }))
    expect(u('locked')).toContain('解放される')
    expect(u('no_token')).toContain('連携')
    expect(u('unavailable')).toContain('Canvasの画面で')
    expect(u(null)).toContain('Canvasの画面で')
  })
})
