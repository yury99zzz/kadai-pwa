// New Quizzes の受験の通信（LTI とクイズAPI を、ブラウザから直接呼ぶ）。
// 根拠: docs/reference/new-quizzes-api/taking-flow.md §12（2026-11-27 の実測）。
//
// - Canvas に触る部分（起動・jwts・native/launch）はサーバー（POST /api/assignments/:id/quiz-launch）が行い、ここへは
//   LTI の access_token と受験セッションのIDだけが渡る。クイズ側から見る IP が本人の IP になる
// - トークンはメモリにだけ置く。保存しない・ログに出さない
// - 呼び先は https の *.instructure.com だけ（サーバーが返した host でも検査する）
// - 受験の開始（PATCH）は取り消せない。呼ぶのは画面が本人の確認を取ってから

import type { ResponseEntry, SessionItem } from './types'
import { buildSubmitBody } from './response'

export type NqConfig = {
  ltiOrigin: string
  accessToken: string
  accountUuid: string
  fetchFn?: typeof fetch
  sleep?: (ms: number) => Promise<void>
}

export type NqErrorKind = 'conflict' | 'already_submitted' | 'forbidden' | 'unauthorized' | 'network' | 'timeout' | 'failed' | 'other'

export class NqError extends Error {
  constructor(
    message: string,
    public kind: NqErrorKind,
    public status?: number,
  ) {
    super(message)
    this.name = 'NqError'
  }
}

export type ParticipantInfo = {
  psid: string
  status: string
  maxAttempts: number | null
  completedAttempts: number | null
  quizSessionId: string
  host: string
  token: string
}

export type QuizSessionJson = {
  id: string
  status: string
  allow_backtracking?: boolean | null
  one_at_a_time_type?: string | null
  quiz?: Record<string, unknown>
  authoritative_result?: { id: string; score: number | null; points_possible: number | null; percentage: number | null; status?: string } | null
  [key: string]: unknown
}

export type ItemResult = {
  position: number
  item_id: string
  score: number | null
  points_possible: number | null
  scored_data?: { correct?: boolean; value?: Record<string, { correct?: boolean }> } | null
}

const ALLOWED_SUFFIX = '.instructure.com'

/** 呼び先は https の *.instructure.com だけ。違えば例外 */
export function assertAllowedOrigin(url: string): string {
  let u: URL
  try {
    u = new URL(url)
  } catch {
    throw new NqError('呼び先のURLが不正です', 'other')
  }
  if (u.protocol !== 'https:' || !u.hostname.toLowerCase().endsWith(ALLOWED_SUFFIX)) {
    throw new NqError('呼び先が許可されていないホストです', 'other')
  }
  return u.origin
}

const defaultSleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))

export class NqClient {
  private fetchFn: typeof fetch
  private sleep: (ms: number) => Promise<void>
  readonly ltiOrigin: string

  constructor(private cfg: NqConfig) {
    this.ltiOrigin = assertAllowedOrigin(cfg.ltiOrigin)
    this.fetchFn = cfg.fetchFn ?? ((...a) => fetch(...a))
    this.sleep = cfg.sleep ?? defaultSleep
  }

  // --- 低レベル ---

  private async call(url: string, init: RequestInit): Promise<Response> {
    let res: Response
    try {
      res = await this.fetchFn(url, { ...init, credentials: 'omit', referrerPolicy: 'no-referrer' })
    } catch {
      throw new NqError('通信に失敗しました。接続を確認してください', 'network')
    }
    return res
  }

  private ltiHeaders(): Record<string, string> {
    return {
      Authorization: `Bearer ${this.cfg.accessToken}`,
      'X-Domain': this.cfg.accountUuid,
      Accept: 'application/json',
      'Content-Type': 'application/json',
    }
  }

  private quizHeaders(token: string): Record<string, string> {
    return { Authorization: token, AuthType: 'Signature', Accept: 'application/json', 'Content-Type': 'application/json' }
  }

  private fail(res: Response, what: string): NqError {
    const s = res.status
    if (s === 401) return new NqError(`${what}：認証が切れました。もう一度開き直してください`, 'unauthorized', s)
    if (s === 403) return new NqError(`${what}：権限がありません`, 'forbidden', s)
    if (s === 409) return new NqError(`${what}：いまは受けられません（別の受験が進行中の可能性があります）`, 'conflict', s)
    if (s === 422) return new NqError(`${what}：要求が受け付けられませんでした。提出状態を確認してください`, 'other', s)
    return new NqError(`${what}に失敗しました（${s}）`, 'other', s)
  }

  private async json<T>(res: Response, what: string): Promise<T> {
    if (!res.ok) throw this.fail(res, what)
    try {
      return (await res.json()) as T
    } catch {
      throw new NqError(`${what}：応答を読めませんでした`, 'other', res.status)
    }
  }

  // --- 受験セッション（LTI） ---

  /** 受験セッションの状態。受験は始めない（読み取りだけ） */
  async participantSession(psid: string): Promise<ParticipantInfo> {
    const res = await this.call(`${this.ltiOrigin}/api/participant_sessions/${encodeURIComponent(psid)}`, { headers: this.ltiHeaders() })
    const j = await this.json<Record<string, any>>(res, '受験の状態の取得')
    const host = assertAllowedOrigin(String(j.host ?? ''))
    return {
      psid,
      status: String(j.participant_session?.status ?? ''),
      maxAttempts: typeof j.max_attempts === 'number' ? j.max_attempts : null,
      completedAttempts: typeof j.completed_attempt_count === 'number' ? j.completed_attempt_count : null,
      quizSessionId: String(j.quiz_api_quiz_session_id ?? ''),
      host,
      token: String(j.token ?? ''),
    }
  }

  /** 受験を始める／再開する（PATCH）。**始めた時点で1回分が使われる。取り消せない** */
  async start(psid: string): Promise<void> {
    const res = await this.call(`${this.ltiOrigin}/api/participant_sessions/${encodeURIComponent(psid)}`, { method: 'PATCH', headers: this.ltiHeaders() })
    if (!res.ok) throw this.fail(res, '受験の開始')
  }

  /** 受験用のトークンを得る（take スコープ） */
  async take(psid: string): Promise<{ host: string; token: string; quizSessionId: string }> {
    const res = await this.call(`${this.ltiOrigin}/api/participant_sessions/${encodeURIComponent(psid)}/take`, { method: 'POST', headers: this.ltiHeaders() })
    const j = await this.json<Record<string, any>>(res, '受験の準備')
    return { host: assertAllowedOrigin(String(j.host ?? '')), token: String(j.token ?? ''), quizSessionId: String(j.quiz_api_quiz_session_id ?? '') }
  }

  /** 受験の確定（提出の後）。失敗しても答えは提出済みなので、呼び出し側は結果の確認に進んでよい */
  async finish(psid: string): Promise<void> {
    const res = await this.call(`${this.ltiOrigin}/api/participant_sessions/${encodeURIComponent(psid)}`, { method: 'PATCH', headers: this.ltiHeaders() })
    if (!res.ok) throw this.fail(res, '受験の確定')
  }

  // --- クイズAPI ---

  async quizTake(host: string, token: string, qid: string): Promise<QuizSessionJson> {
    const res = await this.call(`${host}/api/quiz_sessions/${encodeURIComponent(qid)}/take`, { method: 'POST', headers: this.quizHeaders(token) })
    return this.json<QuizSessionJson>(res, '問題の準備')
  }

  async quizSession(host: string, token: string, qid: string): Promise<QuizSessionJson> {
    const res = await this.call(`${host}/api/quiz_sessions/${encodeURIComponent(qid)}`, { headers: this.quizHeaders(token) })
    return this.json<QuizSessionJson>(res, '受験の状態の取得')
  }

  /** 問題の準備ができる（in_progress）まで待つ。1秒から2倍ずつ最大15秒間隔、90秒まで */
  async waitReady(host: string, token: string, qid: string, timeoutMs = 90_000): Promise<QuizSessionJson> {
    let waited = 0
    let delay = 1000
    for (;;) {
      const s = await this.quizSession(host, token, qid)
      if (s.status === 'in_progress') return s
      if (s.status === 'failed_to_start' || s.status === 'failure') throw new NqError('受験を開始できませんでした。Canvasで受けてください', 'failed')
      if (['creating_responses', 'autograding', 'needs_grading', 'graded'].includes(s.status)) return s // 提出済み
      if (waited >= timeoutMs) throw new NqError('問題の準備に時間がかかっています。もう一度開いてください', 'timeout')
      await this.sleep(delay)
      waited += delay
      delay = Math.min(delay * 2, 15_000)
    }
  }

  /** 問題を取得する（Link ヘッダのページ分割に対応）。選択肢の順は返された順のまま */
  async sessionItems(host: string, token: string, qid: string): Promise<SessionItem[]> {
    const out: SessionItem[] = []
    let url: string | null = `${host}/api/quiz_sessions/${encodeURIComponent(qid)}/session_items`
    const seen = new Set<string>()
    for (let page = 0; url && page < 50; page++) {
      if (assertAllowedOrigin(url) !== assertAllowedOrigin(host) || seen.has(url)) throw new NqError('問題のページ送りが不正です', 'other')
      seen.add(url)
      const res: Response = await this.call(url, { headers: this.quizHeaders(token) })
      const j = await this.json<SessionItem[]>(res, '問題の取得')
      if (!Array.isArray(j)) throw new NqError('問題の取得：応答の形が想定と違います', 'other')
      out.push(...j)
      const m = /<([^>]+)>;\s*rel="?next"?/.exec(res.headers.get('Link') ?? '')
      url = m ? assertAllowedOrigin(m[1]) && m[1] : null
    }
    if (url) throw new NqError('すべての問題を取得できませんでした。提出せず、Canvasで確認してください', 'other')
    return out
  }

  /** 保存済みの答え（再開用）。position → 値 */
  async resumeData(host: string, token: string, qid: string): Promise<Map<number, unknown>> {
    const res = await this.call(`${host}/api/quiz_sessions/${encodeURIComponent(qid)}/session_item_responses/resume_data`, { headers: this.quizHeaders(token) })
    const j = await this.json<{ position: number; user_response?: { value?: unknown } }[]>(res, '保存済みの答えの取得')
    const m = new Map<number, unknown>()
    for (const r of Array.isArray(j) ? j : []) if (r?.user_response && 'value' in r.user_response) m.set(r.position, r.user_response.value)
    return m
  }

  /**
   * 受験を始める・再開する時の、保存済みの答え。1回だけ取り直し、それでも読めなければ止める。
   * 空のまま始めると、Canvas に保存した答えがあることに気づかずに提出してしまうため
   */
  async savedAnswers(host: string, token: string, qid: string): Promise<Map<number, unknown>> {
    try {
      return await this.resumeData(host, token, qid)
    } catch {
      await this.sleep(1000)
    }
    try {
      return await this.resumeData(host, token, qid)
    } catch (e) {
      throw new NqError('Canvasに保存済みの答えがあるか確認できないため、問題を開いていません。少し待ってから、もう一度開いてください。', e instanceof NqError ? e.kind : 'other')
    }
  }

  /** 提出（取り消せない）。成功（200/204）で正常。422（すでに提出済み）は kind=already_submitted の例外 */
  async submit(host: string, token: string, qid: string, entries: ResponseEntry[], browserSessionId: string, now = Date.now()): Promise<void> {
    const body = buildSubmitBody(entries, browserSessionId, { quizSessionId: qid, now })
    const res = await this.call(`${host}/api/quiz_sessions/${encodeURIComponent(qid)}/submit`, {
      method: 'POST',
      headers: this.quizHeaders(token),
      body: JSON.stringify(body),
    })
    if (!res.ok) throw this.fail(res, '提出')
  }

  // --- 結果 ---

  /**
   * 結果用のトークン（results スコープ）。先生が結果の表示を制限している小テスト（`view_permissions.result_view_restricted`）では
   * host・token が返らない（2026-11-27 に過去の8件で確認）ので、restricted: true を返す。
   */
  async resultsAccess(
    psid: string,
  ): Promise<{ restricted: boolean; host: string; token: string; quizSessionId: string; status: string }> {
    const res = await this.call(`${this.ltiOrigin}/api/participant_sessions/${encodeURIComponent(psid)}/results`, { headers: this.ltiHeaders() })
    const j = await this.json<Record<string, any>>(res, '結果の取得')
    const status = String(j.participant_session?.status ?? '')
    const permissions = j.participant_session?.view_permissions
    const hidden = !j.host || !j.token || permissions?.result_view_restricted === true
      || permissions?.can_see_results_items === false || permissions?.can_see_results_page === false
    if (hidden) return { restricted: true, host: '', token: '', quizSessionId: String(j.quiz_api_quiz_session_id ?? ''), status }
    return {
      restricted: false,
      host: assertAllowedOrigin(String(j.host)),
      token: String(j.token),
      quizSessionId: String(j.quiz_api_quiz_session_id ?? ''),
      status,
    }
  }

  /** 採点が終わる（graded）まで待つ。数秒ごと、最大 maxMs まで。終わらなければ最後の状態を返す */
  async waitGraded(host: string, token: string, qid: string, maxMs = 60_000): Promise<QuizSessionJson> {
    let waited = 0
    for (;;) {
      const s = await this.quizSession(host, token, qid)
      if (s.status === 'graded' || s.status === 'needs_grading' || s.status === 'failure' || waited >= maxMs) return s
      await this.sleep(2000)
      waited += 2000
    }
  }

  async itemResults(host: string, token: string, qid: string, resultId: string): Promise<ItemResult[]> {
    let url: string | null = `${host}/api/quiz_sessions/${encodeURIComponent(qid)}/results/${encodeURIComponent(resultId)}/session_item_results`
    const out: ItemResult[] = [], seen = new Set<string>()
    for (let page = 0; url && page < 50; page++) {
      if (assertAllowedOrigin(url) !== assertAllowedOrigin(host) || seen.has(url)) throw new NqError('結果のページ送りが不正です', 'other')
      seen.add(url)
      const res: Response = await this.call(url, { headers: this.quizHeaders(token) })
      const rows = await this.json<ItemResult[]>(res, '問題ごとの結果の取得')
      if (!Array.isArray(rows)) throw new NqError('問題ごとの結果の形が不正です', 'other')
      out.push(...rows)
      url = /<([^>]+)>;\s*rel="?next"?/.exec(res.headers.get('Link') ?? '')?.[1] ?? null
    }
    if (url) throw new NqError('すべての結果を取得できませんでした', 'other')
    return out
  }
}
