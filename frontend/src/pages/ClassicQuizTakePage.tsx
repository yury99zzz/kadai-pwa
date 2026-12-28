import { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { api, type AssignmentDetail, type QuizInfo } from '../api'
import CanvasOpenButton from '../CanvasOpenButton'
import QuestionView from '../quiz/QuestionView'
import SharedSection from '../quiz/SharedSection'
import { QuestionHint } from '../quiz/MemberResponsesPanel'
import type { ResponseSummary } from '../quiz/memberResponses'
import { canonical, type SharedAnswers } from '../quiz/sharedAnswers'
import { autofillEntries, describeEntries } from '../quiz/classicAutofill'
import { allCorrect, bulkFill, unconfirmed, type BulkFill } from '../quiz/bulkFill'
import BulkFillReport, { UnconfirmedNote, questionAnchor, useReveal } from '../quiz/BulkFillReport'
import { classicAnswer, type ClassicSession } from '../quiz/classic'
import { clearDraft, draftConflicts, initialEntries, loadDraft, saveDraft, unsupportedItems } from '../quiz/takeSupport'
import { makeEntry, unansweredNumbers } from '../quiz/response'
import type { ResponseEntry, ResponseValue } from '../quiz/types'
import { attemptsText } from '../quizInfo'
import { QuizBetaNotice, useHideTabs } from '../quiz/QuizFacts'
import { PageHeader } from '../ui'

export default function ClassicQuizTakePage({ item, info, responses }: { item: AssignmentDetail; info: QuizInfo; responses: { summary: ResponseSummary | null; error: string } }) {
  const navigate = useNavigate(), location = useLocation()
  const sharedFirst = useSearchParams()[0].get('shared') === '1'
  const [session, setSession] = useState<ClassicSession | null>(null)
  const [shared, setShared] = useState<SharedAnswers | null>(null)
  const [entries, setEntries] = useState<Record<number, ResponseEntry>>({})
  const [understood, setUnderstood] = useState(false), [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false), [error, setError] = useState('')
  const [conflict, setConflict] = useState<{ draft: Record<number, ResponseValue>; resume: Map<number, unknown> } | null>(null)
  const [auto, setAuto] = useState<{ fingerprint: string; supporters: number; list: { number: number; text: string }[] } | null>(null)
  const [fill, setFill] = useState<BulkFill | null>(null)
  const errorRef = useReveal<HTMLParagraphElement>(error)
  // 提出すると残り回数が変わるので、取り直すまでは null（もう一度受験するボタンを出さない）
  const [current, setCurrent] = useState<QuizInfo | null>(info)
  const action = useRef(false)
  const fingerprintOf = (list: ResponseEntry[]) => canonical(list.map(e => [e.position, e.itemId, e.userResponse.value]).sort((a, b) => Number(a[0]) - Number(b[0])))
  const base = new URL(item.html_url || 'https://nu.instructure.com').origin
  const completed = !!session?.submission && ['complete', 'pending_review'].includes(session.submission.workflow_state)
  const taking = !!session?.submission && !completed && session.items.length > 0
  const key = (s: ClassicSession) => `classic-${item.id}-${s.submission!.id}-${s.submission!.attempt}`
  function accept(s: ClassicSession) {
    setSession(s)
    if (!s.submission || ['complete', 'pending_review'].includes(s.submission.workflow_state)) return
    const resume = new Map(Object.entries(s.responses).map(([p,v]) => [Number(p),v]))
    const draft = loadDraft(localStorage, key(s), s.items)
    const clashes = draftConflicts(resume,draft)
    setConflict(clashes ? { draft, resume } : null)
    setEntries(initialEntries(s.items,resume,clashes ? {} : draft))
  }
  useEffect(() => {
    let alive = true, timer: ReturnType<typeof setTimeout>
    const refresh = async () => {
      try { const value = await api.quizAnswers(item.id); if(alive) setShared(value) } catch { if(alive) setShared(null) }
      if(alive) timer = setTimeout(() => void refresh(), 60_000)
    }
    void refresh()
    api.classicSession(item.id).then(s => { if(alive) accept(s) }).catch(e => { if(alive) setError(e.message) })
    return () => { alive = false; clearTimeout(timer) }
  }, [item.id])
  useHideTabs(taking)
  useEffect(() => {
    if(!taking) return
    const handler = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload',handler)
    return () => window.removeEventListener('beforeunload',handler)
  }, [taking])
  async function start() {
    if(action.current || !understood) return
    action.current = true; setBusy(true); setError('')
    try { accept(await api.classicStart(item.id)); setUnderstood(false) } catch(e) { setError((e as Error).message) }
    finally { action.current = false; setBusy(false) }
  }
  async function send(session: ClassicSession, answers: Record<number, ResponseEntry>) {
    const result = await api.classicSubmit(item.id, { submission_id: session.submission!.id, attempt: session.submission!.attempt,
      fingerprint: session.fingerprint, answers: session.items.filter(i => answers[i.position]).map(i => ({ id: Number(i.item.id), answer: classicAnswer(i,answers[i.position].userResponse.value) })) })
    clearDraft(localStorage,key(session)); setSession(result); setConfirm(false); setAuto(null); setFill(null); setUnderstood(false)
    setCurrent(null)
    api.quizInfo(item.id).then(setCurrent).catch(() => setCurrent({ ...info, attempts: null }))
  }
  async function submit() {
    if(!session?.submission || !confirm || action.current || conflict) return
    action.current = true; setBusy(true); setError('')
    try { await send(session, entries) }
    catch(e) { setError((e as Error).message + ' 入力はこの画面に保持しています。') }
    finally { action.current = false; setBusy(false) }
  }
  // 正解が確認できた回答、なければ多数派を、入れられる問題だけに入れる。この時点では提出しない。
  // 全問が正解と確認できた時だけ、続けて最終確認を出す。
  async function autofill() {
    if(!session?.submission || action.current || conflict) return
    action.current = true; setBusy(true); setError(''); setAuto(null); setFill(null); setConfirm(false)
    try {
      const result = bulkFill(session.items, await api.quizSuggestedAnswers(item.id), { current: entries, previous: fill })
      const next = { ...entries, ...Object.fromEntries(result.entries.map(e => [e.position, e])) }
      setEntries(next); saveDraft(localStorage,key(session),next,session.items)
      if(allCorrect(result)) setAuto({ fingerprint: fingerprintOf(result.entries), supporters: Math.min(...result.filled.map(f => f.supporters)), list: describeEntries(session.items, result.entries) })
      else setFill(result)
    } catch(e) { setError(`${(e as Error).message} 一括入力していません。`) }
    finally { action.current = false; setBusy(false) }
  }
  // 提出の直前にもう一度、正解の回答を取り直して、最終確認で見せた内容と同じ時だけ提出する。
  async function submitAuto() {
    if(!session?.submission || !auto || action.current || conflict) return
    action.current = true; setBusy(true); setError('')
    try {
      const result = autofillEntries(session.items, await api.quizVerifiedAnswers(item.id))
      if(!result.ok || fingerprintOf(result.entries) !== auto.fingerprint || fingerprintOf(Object.values(entries)) !== auto.fingerprint) {
        setAuto(null); setError('正解の回答が変わったか、入力が変わっています。提出していません。もう一度、一括入力から確認してください。'); return
      }
      await send(session, Object.fromEntries(result.entries.map(e => [e.position, e])))
    } catch(e) { setError((e as Error).message + ' 入力はこの画面に保持しています。') }
    finally { action.current = false; setBusy(false) }
  }
  // 提出した後は、残り回数があると確かめられた時だけ、もう一度受けられるようにする
  const attempts = current?.attempts
  const canRetake = !!attempts && (attempts.unlimited || (attempts.remaining ?? 0) > 0)
  const autoActive = !!auto && fingerprintOf(Object.values(entries)) === auto.fingerprint
  const back = () => location.state?.quizReturnTo === `/a/${encodeURIComponent(item.id)}` ? navigate(-1) : navigate(`/a/${encodeURIComponent(item.id)}`, { replace:true, state:{quizDirectReturn:true} })
  const missing = taking && session ? unansweredNumbers(session.items, Object.values(entries)) : []
  const unsure = unconfirmed(fill, entries)
  const sharedPanels = <SharedSection shared={shared} assignmentId={item.id} responses={responses} explicit={sharedFirst} folded={taking} />
  return <><PageHeader title={item.title} back={{ label: '戻る', onClick: back }} />
    {sharedFirst && sharedPanels}
    {error && !taking && <p className="error" role="alert">{error}</p>}
    {!session && !error && <p>受験状態を確認しています…</p>}
    {completed && <div className="card" data-testid="classic-result"><p>提出済みです。採点結果の詳細はCanvasで確認してください。</p></div>}
    {completed && info.in_app && current && !canRetake && <p className="muted">{attempts?.remaining === 0 ? '受験できる回数を使い切っています。' : '残りの受験回数を確認できません。もう一度受ける時は、Canvasで確認してください。'}</p>}
    {!taking && session && info.in_app && (!completed || canRetake) && <div className="card">
      <QuizBetaNotice />
      <p>クラシッククイズをアプリで受けます。開始すると受験回数を1回使い、提出は取り消せません。{completed && attempts && `受験回数：${attemptsText(attempts)}`}</p>
      <label><input type="checkbox" checked={understood} onChange={e=>setUnderstood(e.target.checked)} />説明を理解して開始します</label>
      <button className="primary" disabled={!understood || busy} onClick={() => void start()}>{completed ? 'もう一度受験する' : '受験を開始する'}</button>
    </div>}
    {!taking && !info.in_app && <p>{info.in_app_reason || 'この設定はCanvasで受けてください。'}</p>}
    {taking && session && <>
      {conflict ? <div className="card" role="alertdialog" aria-label="回答の復元確認"><p>Canvasの回答と端末の下書きが異なります。使用する回答を選んでください。</p>
        {session.items.filter(i=>conflict.draft[i.position] !== undefined).map(i=><div key={i.position}><h3>Canvas</h3><QuestionView sessionItem={i} value={conflict.resume.get(i.position) as ResponseValue} onChange={()=>{}} canvasBase={base} readOnly /><h3>端末の下書き</h3><QuestionView sessionItem={i} value={conflict.draft[i.position]} onChange={()=>{}} canvasBase={base} readOnly /></div>)}
        <div className="btn-row">{[false,true].map(local=><button key={String(local)} onClick={()=>{ const next=initialEntries(session.items,conflict.resume,local?conflict.draft:{}); setEntries(next); saveDraft(localStorage,key(session),next,session.items);setConflict(null) }}>{local?'端末の下書きを使う':'Canvasの回答を使う'}</button>)}</div>
      </div> : <>
      {session.items.map(i=><div key={i.position} id={questionAnchor(i.position)} className="quiz-at" tabIndex={-1}><QuestionView sessionItem={i} value={entries[i.position]?.userResponse.value} readOnly={busy} canvasBase={base} onChange={value=>setEntries(previous=>{const next={...previous,[i.position]:makeEntry(i,value)};saveDraft(localStorage,key(session),next,session.items);return next})} /><QuestionHint summary={responses.summary} questionId={String(i.item.id)} /></div>)}
      {responses.summary && unsupportedItems(session.items).length === 0 && <div className="card" data-testid="classic-autofill">
        <p>正解が分かる問題には正解を、分からない問題には多数派の回答を入れます。自分の答えは、正解が分かる時だけ置き換えます。</p>
        <button className="primary" disabled={busy} onClick={()=>void autofill()}>みんなの回答を一括入力する</button>
        {fill && <BulkFillReport fill={fill} entries={entries} missing={missing} />}
        {autoActive && auto && <div role="alertdialog" aria-label="一括入力の最終確認">
          <p>全問題に、正解と採点された回答を入力しました（各問題とも{auto.supporters}人以上が正解でした）。内容を確認してください。Canvasの採点や正解の設定が後から変わると、満点にならないことがあります。</p>
          <ul>{auto.list.map(r=><li key={r.number}>問{r.number}：{r.text}</li>)}</ul>
          <p>この回答で提出しますか？ 提出後は取り消せません。</p>
          <div className="btn-row"><button className="primary" disabled={busy} onClick={()=>void submitAuto()}>はい、この回答で提出する（取り消せません）</button>
          <button disabled={busy} onClick={()=>setAuto(null)}>いいえ（入力だけ残す）</button></div>
        </div>}
      </div>}
      {/* 押したボタンの近くに出す（画面の上に出すと、長い小テストでは気づけない） */}
      {error && <p className="error" role="alert" ref={errorRef}>{error}</p>}
      <div className="card"><p>回答はこの端末に下書き保存されます。提出時にCanvasへ回答保存と提出を行います。</p>
      {unsupportedItems(session.items).length > 0 && <p className="error">未対応の問題形式があります。Canvasで続きを受けてください。</p>}
      {!confirm ? <button disabled={busy || !Object.keys(entries).length || unsupportedItems(session.items).length>0} onClick={()=>setConfirm(true)}>提出する…</button> : <div role="alertdialog" aria-label="提出の確認"><p>提出すると取り消せません。提出しますか？</p>
        {missing.length>0 && <p>未回答の問題があります：問{missing.join('、')}</p>}
        <UnconfirmedNote rows={unsure} />
        <div className="btn-row"><button className="primary" disabled={busy} onClick={()=>void submit()}>提出する（取り消せません）</button><button disabled={busy} onClick={()=>setConfirm(false)}>戻る</button></div></div>}
      </div></>}
    </>}
    <div className="quiz-canvas"><CanvasOpenButton id={item.id} url={item.html_url} /></div>
    {!sharedFirst && sharedPanels}
  </>
}
