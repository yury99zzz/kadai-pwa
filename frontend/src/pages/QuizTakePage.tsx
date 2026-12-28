import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { api, ApiError, type AssignmentDetail, type QuizInfo } from './../api'
import { NqClient, type ItemResult, type ParticipantInfo, type QuizSessionJson } from './../quiz/nqClient'
import ClassicQuizTakePage from './ClassicQuizTakePage'
import { openCanvas } from '../canvasNavigation'
import QuestionView from './../quiz/QuestionView'
import { buildSubmitBody, makeEntry, slugOf, unansweredNumbers } from './../quiz/response'
import { resultDetail, summarizeCorrectAnswers } from './../quiz/resultDetail'
import { clearDraft, draftConflicts, initialEntries, loadDraft, saveDraft, unsupportedItems } from './../quiz/takeSupport'
import { SLUG, type ResponseEntry, type ResponseValue, type SessionItem } from './../quiz/types'
import { attemptsText } from './../quizInfo'
import { SharedAnswerLines, shownAnswers } from './../quiz/SharedAnswerPanel'
import SharedSection from './../quiz/SharedSection'
import { QuestionHint, useResponseSummary } from '../quiz/MemberResponsesPanel'
import { bulkFill, unconfirmed, type BulkFill } from '../quiz/bulkFill'
import BulkFillReport, { UnconfirmedNote, questionAnchor, useReveal } from '../quiz/BulkFillReport'
import { completeItems, findSharedAnswer, retainMatchingEntries, sharedEntries, submissionFingerprint, questionKey, withoutAnswer, type SharedAnswers } from './../quiz/sharedAnswers'
import { QuizBetaNotice, QuizFacts, useHideTabs } from '../quiz/QuizFacts'
import { PageHeader } from '../ui'

// 小テスト（New Quizzes）をアプリで受ける画面。spec「将来の拡張7」。
// - 受験の開始（PATCH）は取り消せない。開始前に確認を取り、本人が押した時だけ始める
// - 提出も取り消せない。提出前に未回答を出して確認する
// - 通信は、サーバーから受け取った LTI のトークンで、ブラウザから直接クイズ側へ行う（トークンはメモリだけ）

type Take = { host: string; token: string; qid: string }

type Phase =
  | { t: 'classic'; info: QuizInfo }
  | { t: 'loading' }
  | { t: 'error'; message: string }
  | { t: 'ready'; info: QuizInfo; p: ParticipantInfo }
  | { t: 'starting'; step: string }
  | { t: 'taking'; items: SessionItem[] }
  | { t: 'submitting' }
  | { t: 'result'; session: QuizSessionJson | null; items: SessionItem[]; results: ItemResult[]; pending: boolean; restricted?: boolean }

const SUBMITTED = new Set(['graded', 'needs_grading'])

function browserSessionId(): string {
  const key = 'nq-browser-session'
  let v = sessionStorage.getItem(key)
  if (!v) {
    v = crypto.randomUUID()
    sessionStorage.setItem(key, v)
  }
  return v
}

function messageOf(e: unknown, fallback: string): string {
  return e instanceof Error ? e.message : fallback
}

export default function QuizTakePage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  const sharedFirst = useSearchParams()[0].get('shared') === '1'
  const detailPath = `/a/${encodeURIComponent(id)}`
  const goBack = () => {
    if (location.state?.quizReturnTo === detailPath) navigate(-1)
    else navigate(detailPath, { replace: true, state: { quizDirectReturn: true } })
  }
  const [item, setItem] = useState<AssignmentDetail | null>(null)
  const [phase, setPhase] = useState<Phase>({ t: 'loading' })
  const [entries, setEntries] = useState<Record<number, ResponseEntry>>({})
  const [understood, setUnderstood] = useState(false)
  const [confirmSubmit, setConfirmSubmit] = useState(false)
  const [notice, setNoticeText] = useState<string | null>(null)
  // 知らせを出す場所。押したボタンの近くに出す（長い小テストで、画面の外に出て気づけないのを防ぐ）
  const [noticeAt, setNoticeAt] = useState<'top' | 'bulk' | 'submit'>('top')
  const setNotice = useCallback((text: string | null, at: 'top' | 'bulk' | 'submit' = 'top') => { setNoticeText(text); setNoticeAt(at) }, [])
  const [fill, setFill] = useState<BulkFill | null>(null)
  const client = useRef<NqClient | null>(null)
  const noticeRef = useReveal<HTMLDivElement>(phase.t === 'taking' && noticeAt !== 'top' && notice)
  const take = useRef<Take | null>(null)
  const itemsRef = useRef<SessionItem[]>([])
  const psidRef = useRef('')
  const [shared, setShared] = useState<SharedAnswers | null>(null)
  const responses = useResponseSummary(id)
  const [confirmShared, setConfirmShared] = useState(false)
  const [sharedChecking, setSharedChecking] = useState(false)
  const [preparedShared, setPreparedShared] = useState<string | null>(null)
  const actionBusy = useRef(false)
  // 提出前の確認中。確認した回答と画面の回答がずれないように、入力を止める
  const [checkingSubmit, setCheckingSubmit] = useState(false)
  const [restoreChoice, setRestoreChoice] = useState<{ items: SessionItem[]; resume: Map<number, unknown>; draft: Record<number, ResponseValue> } | null>(null)

  useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    const refresh = async () => {
      try {
        const value = await api.quizAnswers(id)
        if (alive) setShared(value)
      } catch {
        if (alive) setShared(null)
      }
      if (alive) timer = setTimeout(() => void refresh(), 60_000)
    }
    setShared(null)
    void refresh()
    return () => { alive = false; clearTimeout(timer) }
  }, [id])

  const canvasBase = useMemo(() => {
    try {
      return item?.html_url ? new URL(item.html_url).origin : ''
    } catch {
      return ''
    }
  }, [item])

  const openInCanvas = useCallback(async () => {
    const message = await openCanvas(id, item?.html_url ?? null)
    if (message) setNotice(message)
  }, [id, item])

  // --- 結果 ---
  const showResult = useCallback(
    async (c: NqClient, psid: string) => {
      setPhase({ t: 'result', session: null, items: itemsRef.current, results: [], pending: true })
      try {
        const r = await c.resultsAccess(psid)
        if (r.restricted) {
          // 先生が結果の表示を制限している。提出は済んでいる（点数も出せない）
          setPhase({ t: 'result', session: null, items: itemsRef.current, results: [], pending: false, restricted: true })
          return
        }
        const session = await c.waitGraded(r.host, r.token, r.quizSessionId)
        let items = itemsRef.current
        let results: ItemResult[] = []
        if (SUBMITTED.has(session.status)) {
          try {
            if (items.length === 0) items = await c.sessionItems(r.host, r.token, r.quizSessionId)
            const rid = session.authoritative_result?.id
            if (rid) results = await c.itemResults(r.host, r.token, r.quizSessionId, rid)
          } catch {
            /* 点数だけは出す */
          }
        }
        setPhase({ t: 'result', session, items, results, pending: session.status !== 'graded' })
      } catch (e) {
        setPhase({ t: 'error', message: `結果を読めませんでした（提出は済んでいます）。${messageOf(e, '')}` })
      }
    },
    [],
  )

  // --- 最初の読み込み：条件と受験セッションの状態だけ読む。受験は始めない ---
  useEffect(() => {
    let alive = true
    void (async () => {
      try {
        const [it, info] = await Promise.all([api.assignment(id), api.quizInfo(id)])
        if (!alive) return
        setItem(it)
        if (it.quiz_kind === 'classic') { setPhase({ t:'classic', info }); return }
        if (!info.in_app) {
          setPhase({ t: 'error', message: info.in_app_reason || 'この小テストは、アプリではまだ受けられません。Canvasで受けてください。' })
          return
        }
        const launch = await api.quizLaunch(id)
        if (!alive) return
        const c = new NqClient({ ltiOrigin: launch.lti_origin, accessToken: launch.access_token, accountUuid: launch.account_uuid })
        client.current = c
        psidRef.current = launch.participant_session_id
        const p = await c.participantSession(launch.participant_session_id)
        if (!alive) return
        if (SUBMITTED.has(p.status)) {
          await showResult(c, launch.participant_session_id)
          return
        }
        setPhase({ t: 'ready', info, p })
      } catch (e) {
        if (alive) setPhase({ t: 'error', message: messageOf(e, '読み込めませんでした') })
      }
    })()
    return () => {
      alive = false
    }
  }, [id, showResult])

  useHideTabs(phase.t === 'taking' || phase.t === 'submitting')
  // 受験中にページを離れようとしたら確認（下書きはこの端末に残る）
  useEffect(() => {
    if (phase.t !== 'taking' && phase.t !== 'submitting') return
    const h = (e: BeforeUnloadEvent) => {
      e.preventDefault()
    }
    window.addEventListener('beforeunload', h)
    return () => window.removeEventListener('beforeunload', h)
  }, [phase.t])

  // --- 開始（取り消せない） ---
  async function start(useShared = false) {
    const c = client.current
    if (!c || phase.t !== 'ready' || actionBusy.current) return
    actionBusy.current = true
    setNotice(null)
    setPhase({ t: 'starting', step: '受験を開始しています…' })
    try {
      if (useShared) {
        const fresh = await api.quizAnswers(id)
        setShared(fresh)
        if (!fresh.all_correct_detected || fresh.conflicts || !fresh.answers.some((a) => a.response !== null)) {
          setPhase(phase)
          setNotice('共有正答を確認できなくなったため、受験を開始していません。')
          return
        }
      }
      const psid = psidRef.current
      if (phase.p.status !== 'in_progress') await c.start(psid)
      setPhase({ t: 'starting', step: '問題を準備しています…' })
      const tk = await c.take(psid)
      await c.quizTake(tk.host, tk.token, tk.quizSessionId)
      const ready = await c.waitReady(tk.host, tk.token, tk.quizSessionId)
      if (ready.status !== 'in_progress') {
        await showResult(c, psid)
        return
      }
      const [items, resume] = await Promise.all([
        c.sessionItems(tk.host, tk.token, tk.quizSessionId),
        c.savedAnswers(tk.host, tk.token, tk.quizSessionId),
      ])
      take.current = { host: tk.host, token: tk.token, qid: tk.quizSessionId }
      itemsRef.current = items
      const draft = loadDraft(localStorage, tk.quizSessionId, items)
      const conflict = draftConflicts(resume, draft)
      setFill(null) // 受け直しの時に、前の一括入力の結果を残さない
      setRestoreChoice(conflict ? { items, resume, draft } : null)
      setEntries(initialEntries(items, resume, conflict ? {} : draft))
      setPhase({ t: 'taking', items })
      if (useShared && !conflict) {
        await prepareShared()
      }
    } catch (e) {
      // 開始してしまっていても、Canvas で再開できる
      setPhase({
        t: 'error',
        message: `${messageOf(e, '受験を始められませんでした')}　受験を開始していた場合は、Canvasで続きを受けられます（回数は戻りません）。`,
      })
    } finally { actionBusy.current = false }
  }

  function onChange(si: SessionItem, v: ResponseValue) {
    setEntries((prev) => {
      const next = { ...prev, [si.position]: makeEntry(si, v) }
      if (take.current) saveDraft(localStorage, take.current.qid, next, itemsRef.current)
      return next
    })
  }

  // --- 提出（取り消せない） ---
  async function submit() {
    const c = client.current
    const tk = take.current
    if (!c || !tk || phase.t !== 'taking' || actionBusy.current) return
    actionBusy.current = true
    setCheckingSubmit(true)
    try { await submitEntries(phase.items, Object.values(entries), 'submit') }
    catch (e) { setNotice(messageOf(e, '提出前の確認に失敗しました。回答は保持しています。'), 'submit') }
    finally { actionBusy.current = false; setCheckingSubmit(false) }
  }

  async function submitShared() {
    if (phase.t !== 'taking' || actionBusy.current || !confirmShared || !preparedShared) return
    actionBusy.current = true
    setConfirmShared(false)
    setSharedChecking(true)
    try {
      const { items, selected } = await verifyShared()
      if (submissionFingerprint(items, selected) !== preparedShared) {
        setPreparedShared(null)
        setNotice('確認画面から問題または正答が変わりました。提出していません。もう一度対応を確認してください。', 'bulk')
        return
      }
      const next = Object.fromEntries(selected.map((e) => [e.position, e]))
      setEntries(next)
      if (take.current) saveDraft(localStorage, take.current.qid, next, itemsRef.current)
      await submitEntries(items, selected, 'bulk')
    } catch (e) {
      setNotice(messageOf(e, '正答を確認できなかったため、提出していません。'), 'bulk')
    } finally { actionBusy.current = false; setSharedChecking(false); setPreparedShared(null) }
  }

  // 正答は監視済みデータを読む。Canvasでは本人の受験状態と問題だけを再確認する。
  async function refreshTaking() {
    const c = client.current
    const tk = take.current
    if (!c || !tk) throw new Error('受験の状態を確認できません。提出していません。')
    const fresh = await api.quizAnswers(id)
    setShared(fresh)
    const session = await c.quizSession(tk.host, tk.token, tk.qid)
    if (session.status !== 'in_progress') throw new Error('受験中の状態ではありません。提出していません。Canvasで提出状況を確認してください。')
    const items = await c.sessionItems(tk.host, tk.token, tk.qid)
    if (!completeItems(items, session)) throw new Error('全問題を取得できたことを確認できないため、提出していません。Canvasで確認してください。')
    const previousItems = itemsRef.current
    setEntries((previous) => {
      const retained = retainMatchingEntries(previousItems, items, previous)
      saveDraft(localStorage, tk.qid, retained, items)
      return retained
    })
    itemsRef.current = items
    setPhase({ t: 'taking', items })
    return { items, fresh }
  }

  async function verifyShared() {
    const { items, fresh } = await refreshTaking()
    const selected = sharedEntries(items, fresh)
    if (!selected || unsupportedItems(items).length) {
      const missing = withoutAnswer(items, fresh)
      throw new Error(`${missing.length ? `問${missing.join('、')}の正解が確認できていないため、` : '共有正答を確定できないため、'}提出していません。「みんなの回答を一括入力する」なら、分かる問題だけ入れられます。`)
    }
    return { items, selected }
  }

  async function prepareShared() {
    setSharedChecking(true)
    setConfirmShared(false)
    setPreparedShared(null)
    setNotice(null)
    try {
      const { items, selected } = await verifyShared()
      setPreparedShared(submissionFingerprint(items, selected))
      setConfirmShared(true)
    } catch (e) {
      setNotice(messageOf(e, '正答を確認できませんでした。提出していません。'), 'bulk')
    } finally { setSharedChecking(false) }
  }

  async function previewShared() {
    if (phase.t !== 'taking' || actionBusy.current) return
    actionBusy.current = true
    try { await prepareShared() } finally { actionBusy.current = false }
  }

  async function fillShared() {
    if (phase.t !== 'taking' || actionBusy.current || restoreChoice) return
    actionBusy.current = true
    setSharedChecking(true)
    setConfirmShared(false)
    setPreparedShared(null)
    setConfirmSubmit(false)
    setNotice(null)
    setFill(null)
    try {
      const before = itemsRef.current
      const { items, fresh } = await refreshTaking()
      if (unsupportedItems(items).length) throw new Error('アプリではまだ答えられない形式の問題があるため、一括入力していません。')
      const suggested = await api.quizSuggestedAnswers(id).catch((e) => {
        // みんなの回答が無効（404）・見られない（403）でも、共有された正答は使う。通信の失敗は、入れずに知らせる
        if (e instanceof ApiError && (e.status === 404 || e.status === 403)) return null
        throw e
      })
      const current = retainMatchingEntries(before, items, entries)
      const result = bulkFill(items, suggested, { shared: fresh, current, previous: fill })
      const next = { ...current, ...Object.fromEntries(result.entries.map((entry) => [entry.position, entry])) }
      setEntries(next)
      if (take.current) saveDraft(localStorage, take.current.qid, next, items)
      setFill(result)
    } catch (e) {
      setNotice(messageOf(e, '回答を確認できなかったため、一括入力していません。'), 'bulk')
    } finally { actionBusy.current = false; setSharedChecking(false) }
  }

  async function submitEntries(items: SessionItem[], selected: ResponseEntry[], at: 'bulk' | 'submit') {
    const c = client.current
    const tk = take.current
    if (!c || !tk || restoreChoice) return
    // ここまでの失敗は、必ず提出の前。提出していないことを言い切る
    const notYet = (e: unknown): never => { throw new Error(`${messageOf(e, '提出前の確認に失敗しました')}　まだ提出していません。答えはこの画面に残っています。`) }
    const session = await c.quizSession(tk.host, tk.token, tk.qid).catch(notYet)
    if (session.status !== 'in_progress') throw new Error('受験中の状態ではありません。提出状態をCanvasで確認してください。')
    const current = await c.sessionItems(tk.host, tk.token, tk.qid).catch(notYet)
    if (!completeItems(current, session) || submissionFingerprint(items, selected) !== submissionFingerprint(current, selected)) {
      throw new Error('問題の取得漏れ、重複、または変更を検出しました。提出していません。画面を開き直して確認してください。')
    }
    setConfirmSubmit(false)
    setNotice(null)
    setPhase({ t: 'submitting' })
    try {
      await c.submit(tk.host, tk.token, tk.qid, selected, browserSessionId())
    } catch (e) {
      // エラー応答・通信切断は成功とみなさず、サーバーの状態を再確認する。
      const state = await c.quizSession(tk.host, tk.token, tk.qid).catch(() => null)
      if (!state || !['creating_responses', 'autograding', 'needs_grading', 'graded'].includes(state.status)) {
        setPhase({ t: 'taking', items })
        setNotice(`${messageOf(e, '提出できませんでした')}　提出済みを確認できません。答えはこの画面に残っています。Canvasで状態を確認してから再試行してください。`, at)
        return
      }
    }
    clearDraft(localStorage, tk.qid)
    await c.finish(psidRef.current).catch(() => undefined) // 確定に失敗しても答えは提出済み
    // 一覧の「提出済み」をすぐ反映するため、結果の採点待ちと並行して自分の分の取得を依頼する
    void api.canvasRefresh(true).catch(() => undefined)
    await showResult(c, psidRef.current)
  }

  // --- 画面 ---
  const header = (
    <PageHeader title={item ? item.title : '小テスト'} back={{ label: '戻る', onClick: goBack }} />
  )

  // 共有された正答・みんなの回答。中身がない時は場所を取らない。「共有された正答を見る」から来た時だけ先頭に出す
  const sharedPanels = (
    <SharedSection shared={shared} assignmentId={id} responses={responses} explicit={sharedFirst} />
  )

  if (phase.t === 'classic' && item) return <ClassicQuizTakePage key={item.id} item={item} info={phase.info} responses={responses} />

  if (phase.t === 'loading' || phase.t === 'classic') {
    return (
      <>
        {header}
        <p className="muted">条件を確認しています…</p>
        {/* 条件の確認（Canvasへの問い合わせ）を待たずに、DBだけで出せる「みんなの回答」を先に出す */}
        {sharedPanels}
      </>
    )
  }

  if (phase.t === 'error') {
    return (
      <>
        {header}
        {sharedFirst && sharedPanels}
        <div className="card">
          <p className="error" style={{ marginTop: 0 }}>
            {phase.message}
          </p>
          <div className="btn-row" style={{ marginBottom: 0 }}>
            <button className="primary" onClick={() => void openInCanvas()}>
              Canvasで開く（ログイン不要）
            </button>
          </div>
        </div>
        {!sharedFirst && sharedPanels}
      </>
    )
  }

  if (phase.t === 'starting' || phase.t === 'submitting') {
    return (
      <>
        {header}
        <p className="muted" role="status">
          {phase.t === 'starting' ? phase.step : '提出しています…画面を閉じないでください。'}
        </p>
      </>
    )
  }

  if (phase.t === 'ready') {
    const { info, p } = phase
    const inProgress = p.status === 'in_progress'
    const used = p.completedAttempts ?? 0
    const noAttemptsLeft = !inProgress && p.maxAttempts !== null && used >= p.maxAttempts
    return (
      <>
        {header}
        {sharedFirst && sharedPanels}
        <div className="card" data-testid="quiz-ready">
          {notice && <p className="notice">{notice}</p>}
          <p className="muted" style={{ marginTop: 0 }}>
            小テスト（New Quizzes）をこのアプリで受けます
          </p>
          <QuizBetaNotice />
          <QuizFacts info={info} />
          {noAttemptsLeft ? (
            <p className="notice">受験できる回数を使い切っています。</p>
          ) : (
            <>
              <div className="error" role="alert">
                <p style={{ margin: 0 }}>
                  {inProgress ? '受験は進行中です。再開できます。' : `開始すると、受験回数（${attemptsText(info.attempts)}）のうち1回分が使われます。取り消せません。`}
                </p>
                <p style={{ margin: '6px 0 0' }}>
                  提出も取り消せません。このアプリは、受験中の画面の切り替えなどをCanvas側に送りません。
                  アプリで答えられない形式の問題があった場合は、Canvasで続きを受けてください（使った回数は戻りません）。
                </p>
              </div>
              <label className="row" style={{ cursor: 'pointer' }}>
                <input type="checkbox" checked={understood} onChange={(e) => setUnderstood(e.target.checked)} />
                <span>上の内容を理解して、{inProgress ? '再開' : '開始'}します</span>
              </label>
              <div className="btn-row" style={{ marginBottom: 0 }}>
                <button className="primary" disabled={!understood} onClick={() => void start()}>
                  {inProgress ? '再開する' : '受験を開始する'}
                </button>
                <button onClick={() => void openInCanvas()}>Canvasで受ける</button>
              </div>
              {shared?.all_correct_detected && shared.answers.length > 0 && !shared.conflicts && (
                <div className="notice">
                  <p>受験を{inProgress ? '再開' : '開始'}して、取得した問題と共有正答を照合します。この操作では提出しません。開始後に一致しない場合も受験回数は戻りません。</p>
                  <button disabled={!understood} onClick={() => void start(true)}>受験を{inProgress ? '再開' : '開始'}して正答を確認する</button>
                </div>
              )}
            </>
          )}
        </div>
        {!sharedFirst && sharedPanels}
      </>
    )
  }

  if (phase.t === 'taking' && restoreChoice) {
    const choose = (local: boolean) => {
      const next = initialEntries(restoreChoice.items, restoreChoice.resume, local ? restoreChoice.draft : {})
      setEntries(next)
      if (take.current) saveDraft(localStorage, take.current.qid, next, restoreChoice.items)
      setRestoreChoice(null)
    }
    return <>{header}<div className="card" role="alertdialog" aria-label="回答の復元確認">
      <p>Canvasの保存済み回答と、この端末の下書きが異なります。どちらが新しいか確認できません。使用する回答を選んでください。</p>
      {restoreChoice.items.filter(i => restoreChoice.draft[i.position] !== undefined).map(i => <div key={i.position}>
        <h3>Canvasの保存済み回答</h3>
        <QuestionView sessionItem={i} value={restoreChoice.resume.get(i.position) as ResponseValue | undefined} onChange={() => {}} canvasBase={canvasBase} readOnly />
        <h3>端末の下書き</h3>
        <QuestionView sessionItem={i} value={restoreChoice.draft[i.position]} onChange={() => {}} canvasBase={canvasBase} readOnly />
      </div>)}
      <div className="btn-row">
        <button onClick={() => choose(false)}>Canvasの回答を使う</button>
        <button onClick={() => choose(true)}>端末の下書きを使う</button>
      </div>
    </div></>
  }

  if (phase.t === 'taking') {
    const items = phase.items
    const locked = checkingSubmit || sharedChecking
    const questionCount = items.filter((s) => slugOf(s.item) !== SLUG.noInteraction).length
    const list = Object.values(entries)
    const missing = unansweredNumbers(items, list)
    const unsupported = unsupportedItems(items)
    const unsure = unconfirmed(fill, entries)
    const canFill = !!(shared?.all_correct_detected || shared?.answers.length || responses.summary?.questions.length || confirmShared) && unsupported.length === 0
    // 一括入力の欄がない時は、上に出す
    const at = noticeAt === 'bulk' && !canFill ? 'top' : noticeAt
    const note = notice && <div className="notice" role="alert" ref={noticeRef}>{notice}</div>
    const body = buildSubmitBody(list, browserSessionId(), { quizSessionId: take.current?.qid })
    return (
      <>
        {header}
        {at === 'top' && note}
        {canFill && (
          <div className="card">
            <p>正解が分かる問題には正解を、分からない問題には多数派の回答を入れます。自分の答えは、正解が分かる時だけ置き換えます。</p>
            <div className="btn-row">
              <button className="primary" disabled={locked || !!restoreChoice} onClick={() => void fillShared()}>みんなの回答を一括入力する</button>
              {shared?.all_correct_detected && !confirmShared && <button disabled={locked || !!restoreChoice} onClick={() => void previewShared()}>共有正答と全問題の対応を確認する</button>}
            </div>
            {sharedChecking && <p role="status">みんなの回答と、あなたの今の問題を照合しています。まだ提出していません…</p>}
            {at === 'bulk' && note}
            {fill && <BulkFillReport fill={fill} entries={entries} missing={missing} />}
            {confirmShared && (
              <div role="alertdialog" aria-label="共有正答で提出の確認">
                <p>全問題と共有正答の対応を確認しました。各問題の下に表示した回答で、入力済みの回答を置き換えて提出しますか？ 提出後は取り消せません。</p>
                <div className="btn-row">
                  <button className="primary" disabled={locked} onClick={() => void submitShared()}>はい、選択して提出する</button>
                  <button onClick={() => { setConfirmShared(false); setPreparedShared(null) }}>いいえ</button>
                </div>
              </div>
            )}
          </div>
        )}
        {unsupported.length > 0 && (
          <div className="error" role="alert">
            問{unsupported.map((s) => s.question_number).join('、')}は、アプリではまだ答えられない形式です。このアプリでは提出できません。
            Canvasで続きを受けてください（使った回数は戻りません）。
            <div className="btn-row" style={{ marginBottom: 0 }}>
              <button onClick={() => void openInCanvas()}>Canvasで開く（ログイン不要）</button>
            </div>
          </div>
        )}
        {items.map((si) => (
          <div key={si.position} id={questionAnchor(si.position)} className="quiz-at" tabIndex={-1}>
          <QuestionView
            sessionItem={si}
            value={entries[si.position]?.userResponse.value}
            canvasBase={canvasBase}
            readOnly={locked}
            onChange={(v) => onChange(si, v)}
            onOpenInCanvas={() => void openInCanvas()}
          />
          <SharedAnswerLines answer={findSharedAnswer(si, shared)} />
          <QuestionHint summary={responses.summary} questionId={String(si.item.id)} questionKey={questionKey(si)} shown={shownAnswers(findSharedAnswer(si, shared))} />
          </div>
        ))}
        <div className="card" data-testid="quiz-summary">
          <p style={{ marginTop: 0 }}>
            回答済み：{questionCount - missing.length} / {questionCount}
            {missing.length > 0 && <span className="muted">（未回答：問{missing.join('、')}）</span>}
          </p>
          <p className="muted" style={{ fontSize: 14 }}>
            答えはこの端末に自動で保存されます（閉じても、同じ端末で再開すれば戻ります）。提出するまでサーバーには送られません。
          </p>
          {at === 'submit' && note}
          {!confirmSubmit ? (
            <button className="primary" disabled={locked || unsupported.length > 0 || body.session_item_responses.length === 0} onClick={() => setConfirmSubmit(true)}>
              提出する…
            </button>
          ) : (
            <div className="error" role="alertdialog" aria-label="提出の確認">
              <p style={{ margin: 0 }}>提出すると、答えは変えられません。提出しますか？</p>
              {missing.length > 0 && <p style={{ margin: '6px 0 0' }}>未回答の問題があります：問{missing.join('、')}</p>}
              <UnconfirmedNote rows={unsure} />
              <div className="btn-row" style={{ marginBottom: 0 }}>
                <button className="primary" disabled={locked} onClick={() => void submit()}>
                  {checkingSubmit ? '確認しています…' : '提出する（取り消せません）'}
                </button>
                <button disabled={locked} onClick={() => setConfirmSubmit(false)}>戻る</button>
              </div>
            </div>
          )}
        </div>
      </>
    )
  }

  // result
  const { session, items, results, pending, restricted } = phase
  const ar = session?.authoritative_result
  const { correctCount, allCorrect } = summarizeCorrectAnswers(items, results)
  const fullScore = !pending && typeof ar?.points_possible === 'number' && ar.points_possible > 0 && ar.score === ar.points_possible
  return (
    <>
      {header}
      <div className="card" data-testid="quiz-result">
        <p className="muted" style={{ marginTop: 0 }}>
          提出しました
        </p>
        {restricted && <p data-testid="quiz-restricted">この小テストは、先生の設定で結果（点数や正誤）が表示されません。提出は済んでいます。</p>}
        {pending && !ar && !restricted && <p role="status">採点しています…しばらくしてから、もう一度開いてください。</p>}
        {ar && ar.score !== null && (
          <p className="title" style={{ fontSize: 'var(--t-xl)' }} data-testid="quiz-score">
            {ar.score} / {ar.points_possible} 点
            {typeof ar.percentage === 'number' && <span className="muted">（{Math.round(ar.percentage * 100)}%）</span>}
          </p>
        )}
        {!restricted && (correctCount > 0 || fullScore) && (
          <p role="status" data-testid="quiz-correct-summary">
            {!pending && allCorrect ? '全問正解です。' : fullScore ? '満点です。' : `正解と判定された設問は ${correctCount} 問です。`}
          </p>
        )}
        {results.length > 0 && (
          <ul style={{ listStyle: 'none', padding: 0 }}>
            {[...results]
              .sort((a, b) => a.position - b.position)
              .map((r) => {
                const q = items.find((s) => s.position === r.position)
                const ok = r.scored_data?.correct
                const detail = q ? resultDetail(q, r.scored_data) : []
                return (
                  <li key={r.position} data-testid={`quiz-result-${r.position}`} style={{ marginBottom: 8 }}>
                    {ok === true ? '✓' : ok === false ? '✗' : '・'} 問{q?.question_number ?? r.position}：{r.score ?? '—'} / {r.points_possible ?? '—'} 点
                    {detail.map((d, i) => (
                      <div key={i} className="muted" style={{ fontSize: 14, marginLeft: 18 }} data-testid={`quiz-detail-${r.position}-${i}`}>
                        {d.label && <span>{d.label}：</span>}
                        {d.mine !== null && <span>あなたの答え「{d.mine}」</span>}
                        {d.ok === false && d.correct !== null && <strong>　正解「{d.correct}」</strong>}
                        {d.ok === true && <span>　正解</span>}
                      </div>
                    ))}
                  </li>
                )
              })}
          </ul>
        )}
        <div className="btn-row" style={{ marginBottom: 0 }}>
          <button onClick={() => void openInCanvas()}>Canvasで結果を見る</button>
        </div>
      </div>
      {sharedPanels}
    </>
  )
}
