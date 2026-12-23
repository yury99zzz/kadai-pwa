import { describe, expect, it } from 'vitest'

import { NqClient, NqError, assertAllowedOrigin } from './nqClient'
import { makeEntry } from './response'
import type { SessionItem } from './types'

const LTI = 'https://nu.quiz-lti-sin-prod.instructure.com'
const QAPI = 'https://nu.quiz-api-sin-prod.instructure.com'

type Call = { method: string; url: string; headers: Record<string, string>; body: string | null; credentials?: RequestCredentials }

function setup(handler: (c: Call) => Response | Promise<Response>) {
  const calls: Call[] = []
  const fetchFn = (async (url: string, init: RequestInit = {}) => {
    const c: Call = {
      method: init.method ?? 'GET',
      url,
      headers: (init.headers ?? {}) as Record<string, string>,
      body: typeof init.body === 'string' ? init.body : null,
      credentials: init.credentials,
    }
    calls.push(c)
    return handler(c)
  }) as unknown as typeof fetch
  const sleeps: number[] = []
  const client = new NqClient({
    ltiOrigin: LTI,
    accessToken: 'LTI-ACCESS',
    accountUuid: 'acct-1',
    fetchFn,
    sleep: async (ms) => {
      sleeps.push(ms)
    },
  })
  return { client, calls, sleeps }
}

const json = (body: unknown, init: ResponseInit = {}) => new Response(JSON.stringify(body), { status: 200, ...init })

describe('assertAllowedOrigin', () => {
  it('https の *.instructure.com だけ', () => {
    expect(assertAllowedOrigin(`${QAPI}/x`)).toBe(QAPI)
    for (const bad of ['http://nu.instructure.com', 'https://evil.example.com', 'https://instructure.com.evil.com', 'https://a.instructure.com.evil.com/x', 'not a url']) {
      expect(() => assertAllowedOrigin(bad)).toThrow(NqError)
    }
  })
  it('許可外の LTI ホストでは作れない', () => {
    expect(() => new NqClient({ ltiOrigin: 'https://evil.example.com', accessToken: 't', accountUuid: 'a' })).toThrow()
  })
})

describe('受験の通信', () => {
  it('21ページ目も取得し、上限で続きがある場合は不完全な一覧を返さない', async () => {
    let page = 0
    const { client } = setup(() => {
      page++
      return new Response(JSON.stringify([{ position: page }]), { headers: page < 21 ? {
        Link: `<${QAPI}/api/quiz_sessions/777/session_items?page=${page + 1}>; rel=next`,
      } : {} })
    })
    expect(await client.sessionItems(QAPI, 'token', '777')).toHaveLength(21)
    let more = 0
    const unlimited = setup(() => new Response('[]', { headers: {
      Link: `<${QAPI}/api/quiz_sessions/777/session_items?page=${++more}>; rel="next"`,
    } }))
    await expect(unlimited.client.sessionItems(QAPI, 'token', '777')).rejects.toThrow('すべての問題')
  })

  it('ページ送りが循環したり別ホストに移る場合は停止する', async () => {
    const loop = setup(() => new Response('[]', { headers: { Link: `<${QAPI}/api/quiz_sessions/777/session_items>; rel="next"` } }))
    await expect(loop.client.sessionItems(QAPI, 'token', '777')).rejects.toThrow('ページ送り')
    const other = setup(() => new Response('[]', { headers: { Link: '<https://other.instructure.com/items>; rel="next"' } }))
    await expect(other.client.sessionItems(QAPI, 'token', '777')).rejects.toThrow('ページ送り')
  })
  it('参加の状態を読む（受験は始めない）。Bearer と X-Domain を付ける', async () => {
    const { client, calls } = setup(() =>
      json({ quiz_api_quiz_session_id: 777, max_attempts: 1, completed_attempt_count: 0, host: QAPI, token: 'QTOKEN', participant_session: { status: 'pending' } }),
    )
    const p = await client.participantSession('555')
    expect(p).toMatchObject({ status: 'pending', maxAttempts: 1, completedAttempts: 0, quizSessionId: '777', host: QAPI, token: 'QTOKEN' })
    expect(calls).toHaveLength(1)
    expect(calls[0].method).toBe('GET')
    expect(calls[0].headers.Authorization).toBe('Bearer LTI-ACCESS')
    expect(calls[0].headers['X-Domain']).toBe('acct-1')
    expect(calls[0].credentials).toBe('omit')
  })

  it('サーバーが返した host が許可外なら使わない（トークンを送らない）', async () => {
    const { client } = setup(() => json({ quiz_api_quiz_session_id: 1, host: 'https://evil.example.com', token: 'T', participant_session: {} }))
    await expect(client.participantSession('1')).rejects.toBeInstanceOf(NqError)
  })

  it('開始と確定は PATCH（本文なし）。409 は conflict', async () => {
    const { client, calls } = setup((c) => (c.url.endsWith('/9') ? new Response('{}', { status: 409 }) : json({ status: 'in_progress' })))
    await client.start('5')
    expect(calls[0]).toMatchObject({ method: 'PATCH', body: null })
    await expect(client.start('9')).rejects.toMatchObject({ kind: 'conflict', status: 409 })
    await client.finish('5')
    expect(calls[2]).toMatchObject({ method: 'PATCH', body: null })
  })

  it('クイズAPI には Authorization を Bearer なしでそのまま、AuthType: Signature を付ける', async () => {
    const { client, calls } = setup(() => json({ id: '777', status: 'in_progress' }))
    await client.quizSession(QAPI, 'QTOKEN', '777')
    expect(calls[0].headers.Authorization).toBe('QTOKEN')
    expect(calls[0].headers.AuthType).toBe('Signature')
  })

  it('準備完了（in_progress）まで待つ。待ち時間は 1 秒から 2 倍ずつ', async () => {
    let n = 0
    const { client, sleeps } = setup(() => json({ id: '1', status: ++n < 4 ? 'starting' : 'in_progress' }))
    const s = await client.waitReady(QAPI, 'T', '1')
    expect(s.status).toBe('in_progress')
    expect(sleeps).toEqual([1000, 2000, 4000])
  })

  it('開始に失敗したら failed、時間内に準備できなければ timeout', async () => {
    const a = setup(() => json({ id: '1', status: 'failed_to_start' }))
    await expect(a.client.waitReady(QAPI, 'T', '1')).rejects.toMatchObject({ kind: 'failed' })
    const b = setup(() => json({ id: '1', status: 'starting' }))
    await expect(b.client.waitReady(QAPI, 'T', '1', 5000)).rejects.toMatchObject({ kind: 'timeout' })
  })

  it('問題の取得は Link ヘッダのページ分割に従う。許可外の次ページは辿らない', async () => {
    const item = (pos: number) => ({ position: pos, question_number: pos, item: { id: String(pos), item_body: '', interaction_type: { slug: 'choice' }, interaction_data: {} } })
    let n = 0
    const { client, calls } = setup(() => {
      n++
      if (n === 1) return json([item(1)], { headers: { Link: `<${QAPI}/api/quiz_sessions/1/session_items?page=2>; rel="next"` } })
      return json([item(2)])
    })
    const items = await client.sessionItems(QAPI, 'T', '1')
    expect(items.map((i) => i.position)).toEqual([1, 2])
    expect(calls).toHaveLength(2)
    const evil = setup(() => json([item(1)], { headers: { Link: '<https://evil.example.com/x>; rel="next"' } }))
    await expect(evil.client.sessionItems(QAPI, 'T', '1')).rejects.toBeInstanceOf(NqError)
  })

  it('再開データを position → 値にする', async () => {
    const { client } = setup(() => json([{ position: 3, item_id: '9', user_response: { value: [{ id: 'b', value: 'c', type: 'Text' }] } }]))
    const m = await client.resumeData(QAPI, 'T', '1')
    expect(m.get(3)).toEqual([{ id: 'b', value: 'c', type: 'Text' }])
  })

  it('保存済みの答えは1回だけ取り直し、読めなければ空で始めずに止める', async () => {
    let n = 0
    const retry = setup(() => (++n === 1 ? new Response(null, { status: 500 }) : json([{ position: 1, user_response: { value: 'a' } }])))
    expect((await retry.client.savedAnswers(QAPI, 'T', '1')).get(1)).toBe('a')
    const down = setup(() => new Response(null, { status: 500 }))
    await expect(down.client.savedAnswers(QAPI, 'T', '1')).rejects.toThrow('保存済みの答えがあるか確認できない')
    expect(down.calls).toHaveLength(2)
    expect((await setup(() => json([])).client.savedAnswers(QAPI, 'T', '1')).size).toBe(0)
  })

  it('提出は実測の本文で送る。422 だけでは提出済みと判断しない', async () => {
    const si: SessionItem = {
      position: 1,
      question_number: 1,
      item: { id: '40', item_body: '', interaction_type: { slug: 'rich-fill-blank' }, interaction_data: {} },
    }
    const entry = makeEntry(si, [{ id: 'blank-1', value: 'choice-9', type: 'Text' }], { now: 1 })
    const ok = setup(() => new Response(null, { status: 200 }))
    await ok.client.submit(QAPI, 'QTOKEN', '777', [entry], 'browser-uuid', 12345)
    expect(ok.calls[0].method).toBe('POST')
    expect(ok.calls[0].url).toBe(`${QAPI}/api/quiz_sessions/777/submit`)
    expect(JSON.parse(ok.calls[0].body!)).toEqual({
      session_item_responses: [
        {
          position: 1,
          itemId: '40',
          userResponse: { value: [{ id: 'blank-1', value: 'choice-9', type: 'Text' }] },
          clientTimestamp: 12345,
          quizSessionId: '777',
          id: '777_1',
        },
      ],
      submission_source: 'browser_session_id:browser-uuid',
    })
    expect(ok.calls[0].body).not.toMatch(/QTOKEN|LTI-ACCESS/)
    const dup = setup(() => new Response('{}', { status: 422 }))
    await expect(dup.client.submit(QAPI, 'T', '777', [entry], 'b')).rejects.toMatchObject({ kind: 'other' })
  })

  it('通信できない時は network のエラー（例外の中身にトークンを入れない）', async () => {
    const { client } = setup(() => {
      throw new TypeError('Failed to fetch')
    })
    const err = await client.participantSession('1').catch((e) => e)
    expect(err).toMatchObject({ kind: 'network' })
    expect(String(err.message)).not.toMatch(/LTI-ACCESS/)
  })
})

describe('結果', () => {
  it('採点が終わるまで待ち、問題ごとの結果を読む', async () => {
    let n = 0
    const { client, sleeps } = setup((c) => {
      if (c.url.endsWith('/results')) return json({ host: QAPI, token: 'RTOKEN', quiz_api_quiz_session_id: 777, participant_session: { status: 'needs_grading' } })
      if (c.url.endsWith('/session_item_results')) return json([{ position: 1, item_id: '40', score: 1, points_possible: 1, scored_data: { correct: true } }])
      return json({ id: '777', status: ++n < 3 ? 'autograding' : 'graded', authoritative_result: { id: '99', score: 4, points_possible: 4, percentage: 1 } })
    })
    const r = await client.resultsAccess('555')
    expect(r).toMatchObject({ restricted: false, host: QAPI, token: 'RTOKEN', quizSessionId: '777', status: 'needs_grading' })
    const s = await client.waitGraded(r.host, r.token, r.quizSessionId)
    expect(s.status).toBe('graded')
    expect(sleeps).toEqual([2000, 2000])
    const items = await client.itemResults(r.host, r.token, r.quizSessionId, s.authoritative_result!.id)
    expect(items[0].scored_data?.correct).toBe(true)
  })

  it('先生が結果の表示を制限している小テストでは restricted（host・token が返らない）', async () => {
    const { client } = setup(() =>
      json({
        attempt_history: [{ id: 1, authoritative: true, percentage: null, quiz_api_quiz_session_id: 7 }],
        participant_session: { status: 'graded', view_permissions: { result_view_restricted: true }, can_see_results_page: false, can_see_results_items: false },
      }),
    )
    const r = await client.resultsAccess('555')
    expect(r).toMatchObject({ restricted: true, host: '', token: '', status: 'graded' })
  })
})


describe('New Quizzes result visibility', () => {
  it('does not return result credentials when the instructor hides items or the results page', async () => {
    for (const permission of ['can_see_results_items', 'can_see_results_page']) {
      const { client } = setup(() => new Response(JSON.stringify({ host: QAPI, token: 'SECRET', quiz_api_quiz_session_id:'7', participant_session:{status:'graded',view_permissions:{[permission]:false}} }),{status:200}))
      expect(await client.resultsAccess('p')).toMatchObject({restricted:true,host:'',token:''})
    }
  })
})


describe('New Quizzes result pages', () => {
  it('reads every result page and refuses circular or cross-origin pagination', async () => {
    const next = `${QAPI}/page2`
    const { client, calls } = setup(c => new Response(JSON.stringify([{position:c.url === next ? 2 : 1}]), {status:200,headers:c.url === next ? {} : {Link:`<${next}>; rel="next"`}}))
    expect(await client.itemResults(QAPI,'T','q','r')).toHaveLength(2)
    expect(calls).toHaveLength(2)
    for (const url of [`${QAPI}/api/quiz_sessions/q/results/r/session_item_results`, 'https://evil.example/x']) {
      const other = setup(() => new Response('[]',{status:200,headers:{Link:`<${url}>; rel="next"`}}))
      await expect(other.client.itemResults(QAPI,'T','q','r')).rejects.toThrow(/ページ送り|許可/)
      expect(other.calls).toHaveLength(1)
    }
  })
})
