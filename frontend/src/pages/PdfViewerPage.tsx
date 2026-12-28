import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import type { PDFDocumentProxy, RenderTask } from 'pdfjs-dist'

import { api, type TextbookAnswers } from './../api'
import { recall, remember } from '../cache'
import Icon from '../Icon'
import SlideOverlay, { SlideToggleButton, isInSlides, useSlideState } from '../SlideOverlay'
import { legacyBookId, updateBook, listBooks, paper, readBook, resolveBook } from '../books'
import { localPdf, openPdf } from '../pdfLib'
import { canvasResolution, usePdfPixelRatio } from '../pdfPixelRatio'
import { loadPdfPage, pdfPositionKey, savePdfPage } from '../pdfPosition'
import { LoadError, Loading, usePageTitle } from '../ui'

// 授業資料の PDF（解答表示版・Canvas の資料・バックアップ）を、アプリの中で開く画面。
// ?k= で取り出し元を選ぶ（なければ解答表示版）。
// ホーム画面のアプリは、PDF を直接開くと戻るボタンがなく戻れなくなる（iPhone）ので、
// 上に「← 戻る」の帯を付けて、PDF.js でページごとに描く。
export default function PdfViewerPage({ owner }: { owner?: string }) {
  const { id } = useParams()
  const [params] = useSearchParams()
  const name = params.get('n') ?? '資料.pdf'
  const kind = params.get('k')
  if ((!id || id === '0') && (kind === 'textbook' || kind === 'web-textbook')) {
    return <LegacyBook key={JSON.stringify([name, kind])} owner={owner} name={name} kind={kind} />
  }
  return <PdfViewer owner={owner} key={JSON.stringify([id, name, kind])} id={id} name={name} kind={kind} />
}

function LegacyBook({ owner, name, kind }: { owner?: string; name: string; kind: string }) {
  const [id, setId] = useState<number | undefined>(() => {
    // 取り込み済みの本はオフラインでも開けるよう、教材一覧の保存分を先に使う。
    try { return legacyBookId(name, JSON.parse(localStorage.getItem('stroke.catalog') ?? '[]')) }
    catch { return legacyBookId(name, []) }
  })
  useEffect(() => {
    if (id !== undefined) return
    let cancelled = false
    void api.textbooks().then(books => {
      if (!cancelled) setId(legacyBookId(name, books) ?? 0)
    }).catch(() => { if (!cancelled) setId(0) })
    return () => { cancelled = true }
  }, [id, name])

  if (id === undefined) return <Loading />
  if (!id) return <LoadError message={kind === 'textbook' ? '授業の一覧からPDFを取り込んでください' : '教科書が見つかりません'}
    onRetry={() => setId(undefined)} />
  return <PdfViewer owner={owner} id={String(id)} name={name} kind={kind} />
}

function PdfViewer({ id, name, kind, owner }: { owner?: string; id: string | undefined; name: string; kind: string | null }) {
  const navigate = useNavigate()
  const [file, setFile] = useState<File | null>(null)
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const heading = usePageTitle(name)
  const [current, setCurrent] = useState(1)
  // 前回見ていたページ（開き直したらそこから）。最初の位置に戻り終えるまでは保存しない
  const serverBook = kind === 'web-textbook'
  const positionKey = kind === 'textbook' || serverBook
    ? 'book.' + owner + '.' + id + (serverBook ? '.web' : '')
    : pdfPositionKey(kind, id, name)
  const ratioKey = `ratio.${positionKey}`
  // 下の帯の高さ（ボタンが増えて2段になっても、解答とスライドがその上に出るように）
  const bar = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = bar.current
    if (!el) return
    const root = document.documentElement.style
    const ro = new ResizeObserver(() => root.setProperty('--pdf-bar-h', `${el.offsetHeight}px`))
    ro.observe(el)
    return () => {
      ro.disconnect()
      root.removeProperty('--pdf-bar-h')
    }
  }, [])
  const savedPage = useMemo(() => loadPdfPage(positionKey), [positionKey])
  const restored = useRef(savedPage === undefined)
  // 1ページ目の縦横比が分かるまで、各ページの高さは仮の値。その間に移動すると、後で伸びて違うページに着地する
  const [sizeReady, setSizeReady] = useState(false)
  const markSizeReady = useCallback(() => setSizeReady(true), [])
  const [book, setBook] = useState<ReturnType<typeof resolveBook>>(null)
  const [rawLabels, setRawLabels] = useState<string[] | null>(null)
  const [answers, setAnswers] = useState<TextbookAnswers>({})
  const jump = useRef<(n: number) => void>(() => {})
  const total = book?.count ?? pdf?.numPages ?? 0
  const offset = book?.offset ?? 0
  const [webAnchors, setWebAnchors] = useState<Record<number, number>>(() => {
    if (!serverBook) return {}
    try { return JSON.parse(localStorage.getItem(positionKey + '.anchors') ?? '{}') }
    catch { return {} }
  })
  const labels = useMemo(() => book || serverBook ? Array.from({ length: total }, (_, i) =>
    paper(i + offset + 1, rawLabels, book?.meta.anchors ?? webAnchors)) : [], [book, total, offset, rawLabels, serverBook, webAnchors])
  const answerData = Object.keys(answers).length ? { labels, answers } : null

  async function correct() {
    if (!owner || (!book && !serverBook)) return
    const n = current + offset
    const value = prompt('PDF ' + n + 'ページの紙面番号（空欄でこの補正を削除）\n登録済み ' +
      Object.entries(book?.meta.anchors ?? webAnchors).map(([a,b]) => a + '→' + b).join('、'), labels[current - 1])
    if (value === null) return
    const anchors = { ...(book?.meta.anchors ?? webAnchors) }
    if (!value.trim()) delete anchors[n]
    else if (/^[1-9]\d{0,6}$/.test(value)) anchors[n] = Number(value)
    else return alert('正の整数を入力してください')
    if (!book) {
      try {
        localStorage.setItem(positionKey + '.anchors', JSON.stringify(anchors))
        setWebAnchors(anchors)
      } catch { alert('補正を保存できませんでした') }
      return
    }
    const meta = { ...book.meta, anchors }
    try { await updateBook(owner, meta, { anchors }); setBook({ ...book, meta }) }
    catch { alert('補正を保存できませんでした') }
  }
  const [showAnswers, setShowAnswers] = useState(false)
  const width = useViewWidth()
  const [slides, updateSlides] = useSlideState(positionKey)

  useEffect(() => {
    let cancelled = false
    let doc: PDFDocumentProxy | null = null
    setError(null)
    // 開く動きの間は、描く準備（重い）を始めない。紙が着くまでは白いままなので、待っても遅くは見えない
    const landed = new Promise<void>((r) => window.setTimeout(r, document.documentElement.dataset.nav === 'open' ? 420 : 0))
    void (async () => {
      try {
        if (serverBook) {
          doc = await openPdf({
            url: api.webTextbookUrl(Number(id)), withCredentials: true,
            rangeChunkSize: 2 * 1024 * 1024, disableAutoFetch: true, disableStream: true,
          }).promise
          if (cancelled) { void doc.destroy(); return }
          setRawLabels(await doc.getPageLabels().catch(() => null))
          if (!cancelled) setPdf(doc)
          return
        }
        if (kind === 'textbook') {
          const found = owner && resolveBook(await listBooks(owner), Number(id))
          if (!found || !owner) throw Error('授業の一覧からPDFを取り込んでください')
          const f = await readBook(owner, found.meta)
          if (!f) throw Error('保存データが消去されています。もう一度取り込んでください')
          if (cancelled) return
          doc = await localPdf(f).promise
          setRawLabels(await doc.getPageLabels().catch(() => null))
          if (cancelled) {
            void doc.destroy()
            return
          }
          setBook(found)
          setFile(f)
          setAnswers(found.meta.answers ?? {})
          setPdf(doc)
          return
        }
        const get =
          kind === 'material' ? api.downloadMaterial : kind === 'backup' ? api.downloadBackup : api.downloadUnblocked
        const f = await get(Number(id), name)
        if (cancelled) return
        setFile(f)
        await landed
        if (cancelled) return
        doc = await openPdf({ data: new Uint8Array(await f.arrayBuffer()) }).promise
        if (cancelled) {
          void doc.destroy()
          return
        }
        setPdf(doc)
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : '開けませんでした')
      }
    })()
    return () => {
      cancelled = true
      if (doc) void doc.destroy()
    }
  }, [id, name, kind, attempt])

  useEffect(() => {
    if (!pdf || !owner || (serverBook ? Number(id) : book?.meta.id) !== 400) return
    const controller = new AbortController()
    void api.textbookAnswers(400, controller.signal).then(fresh => {
      if (controller.signal.aborted || !Object.keys(fresh).length) return
      setAnswers(fresh)
      if (book) return updateBook(owner, book.meta, { answers: fresh })
    }).catch(() => undefined)
    return () => controller.abort()
  }, [pdf, owner, book?.meta.version, serverBook, id])

  useEffect(() => {
    if (restored.current) return
    const events = ['wheel', 'touchmove', 'keydown', 'pointerdown'] as const
    // スライドだけを触った時は、教科書のページはまだ動いていない
    const arm = (e: Event) => {
      if (isInSlides(e)) return
      restored.current = true
      for (const name of events) window.removeEventListener(name, arm)
    }
    for (const e of events) window.addEventListener(e, arm, { passive: true })
    return () => {
      for (const e of events) window.removeEventListener(e, arm)
    }
  }, [])

  useEffect(() => {
    if (!pdf) return
    if (!restored.current) {
      if (current !== Math.min(savedPage ?? 1, total)) return
      restored.current = true
    }
    savePdfPage(positionKey, current)
  }, [pdf, current, savedPage, positionKey])

  function back() {
    // 履歴がなければ（直接開いた時）資料の一覧へ
    if (window.history.length > 1) navigate(-1)
    else navigate('/materials', { replace: true })
  }

  return (
    <>
      {/* 紙面を広く使うため、見出しは1段。ページの移動などは、下のタブの代わりの帯に置く（App がタブを隠す） */}
      <header className="top pdf-top">
        <button type="button" className="icon-btn" aria-label="戻る" onClick={back}>
          <Icon name="chevronLeft" size={20} />
        </button>
        <h1 className="one-line" ref={heading} tabIndex={-1}>
          {name}
        </h1>
        {file && <SaveButton file={file} />}
        {serverBook && <a className="btn primary" download={name + '.pdf'} href={api.webTextbookUrl(Number(id), true)}>保存</a>}
        {(book || serverBook) && <button className="small" aria-label="補正" title="紙面ページを補正" onClick={correct}>
          {labels[current - 1] && labels[current - 1] !== String(current) ? 'p.' + labels[current - 1] : '補正'}
        </button>}
      </header>
      {error && <LoadError message={error} onRetry={() => setAttempt((n) => n + 1)} />}
      {/* 届くまでは白い紙だけを1ページ目の場所に置く。一覧の行から立ち上がった紙は、ここに重なって着く（motion.tsx） */}
      {!pdf && !error && (
        <div data-paper className="pdf-paper" style={{ height: width * (recall<number>(ratioKey) ?? RATIO) }}>
          <Loading />
        </div>
      )}
      {pdf && <Pages total={total} offset={offset} pdf={pdf} width={width} ratioKey={ratioKey} onReady={markSizeReady} />}
      <SlideOverlay bookName={name} state={slides} update={updateSlides} />
      {showAnswers && answerData && (
        <AnswerPanel labels={labels} go={n => jump.current(n)} page={answerData.labels[current - 1]} answers={answerData.answers} />
      )}
      <div className="pdf-bar" ref={bar} role="toolbar" aria-label="PDFの操作">
        {pdf && total > 1 && (
          <PageJump
            total={total} jump={jump}
            current={current}
            setCurrent={setCurrent}
            startAt={sizeReady ? savedPage : undefined}
          />
        )}
        <span className="pdf-bar-gap" />
        {answerData && (
          <button type="button" className="small" aria-pressed={showAnswers} onClick={() => setShowAnswers((shown) => !shown)}>
            解答
          </button>
        )}
        <SlideToggleButton state={slides} update={updateSlides} />
      </div>
    </>
  )
}

function AnswerPanel({ page, answers, labels, go }: { labels: string[]; go: (n: number) => void; page: string; answers: TextbookAnswers }) {
  const groups = Object.hasOwn(answers, page) ? answers[page] : undefined
  return (
    <>
      <div className="pdf-answer-space" aria-hidden="true" />
      <section className="card pdf-answers" aria-labelledby="pdf-answer-title" tabIndex={0} key={page}>
        <h2 id="pdf-answer-title">p.{page} の解答例</h2>
        <select aria-label="単語・解答から移動" value={page} onChange={e => go(labels.lastIndexOf(e.target.value) + 1)}>
          {!groups && <option value={page}>ページを選択</option>}
          {Object.keys(answers).filter(k => labels.includes(k)).map(k => <option key={k} value={k}>p.{k}</option>)}
        </select>
        {groups ? Object.entries(groups).map(([label, items]) => (
          <div key={label}>
            <h3>{label}</h3>
            <ol>
              {items.map((answer, index) => <li key={index}>{answer}</li>)}
            </ol>
          </div>
        )) : <p className="muted">このページに掲載している解答例はありません。</p>}
      </section>
    </>
  )
}

// ページ指定で移動する（ページ数の多い PDF 用）。今見ているページも出す。
// 各ページの箱に data-pdf-page を付けてあるので、そこへスクロールする
function PageJump({ total, current, setCurrent, startAt, jump }: {
  jump: React.MutableRefObject<(n: number) => void>
  total: number; current: number; setCurrent: (page: number) => void; startAt?: number
}) {
  const [text, setText] = useState('1')
  const [editing, setEditing] = useState(false)
  // ボタンや番号で選んだページ。最後のほうの低いページは上まで届かないので、利用者が自分で送るまでは選んだほうを出す
  const chosen = useRef(false)

  // スクロールに合わせて「今見ているページ」を更新（入力中は触らない）
  useEffect(() => {
    let raf = 0
    const update = () => {
      raf = 0
      if (chosen.current) return
      const header = document.querySelector('header.top')
      const top = (header?.getBoundingClientRect().bottom ?? 0) + 8
      // 一番下まで来たら最後のページ（低いページが並ぶと、最後のページは上まで届かない）
      if (window.scrollY > 0 && window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2) {
        setCurrent(total)
        return
      }
      const boxes = document.querySelectorAll<HTMLElement>('[data-pdf-page]')
      for (const el of boxes) {
        if (el.getBoundingClientRect().bottom > top) {
          setCurrent(Number(el.dataset.pdfPage))
          return
        }
      }
    }
    const onScroll = () => {
      if (!raf) raf = requestAnimationFrame(update)
    }
    const release = (e: Event) => {
      if (!(e.target instanceof Element && e.target.closest('.pdf-bar'))) chosen.current = false
    }
    const moves = ['wheel', 'touchmove', 'keydown', 'mousedown'] as const
    for (const m of moves) window.addEventListener(m, release, { passive: true })
    window.addEventListener('scroll', onScroll, { passive: true })
    update()
    return () => {
      for (const m of moves) window.removeEventListener(m, release)
      window.removeEventListener('scroll', onScroll)
      if (raf) cancelAnimationFrame(raf)
    }
  }, [total, setCurrent])

  useEffect(() => {
    if (!editing) setText(String(current))
  }, [current, editing])

  function go(n: number) {
    const page = Math.min(total, Math.max(1, Math.round(n)))
    const el = document.querySelector<HTMLElement>(`[data-pdf-page="${page}"]`)
    if (!el) return
    const header = document.querySelector('header.top')
    const offset = (header?.getBoundingClientRect().height ?? 0) + 4
    chosen.current = true
    window.scrollTo({ top: window.scrollY + el.getBoundingClientRect().top - offset })
    setCurrent(page)
    setText(String(page))
  }

  useEffect(() => { jump.current = go })

  // 開いた時に、前回のページへ移る。ページの高さは描くたびに確定して変わるので、
  // 利用者が触るか 2.5 秒たつまでは、変わるたびに同じページへ合わせ直す
  const started = useRef(false)
  useEffect(() => {
    if (started.current || !startAt || startAt <= 1) return
    started.current = true
    let active = true
    const stop = (e?: Event) => {
      if (e && isInSlides(e)) return
      active = false
    }
    const events = ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const
    for (const e of events) window.addEventListener(e, stop, { passive: true })
    const raf = requestAnimationFrame(() => go(startAt))
    const first = document.querySelector<HTMLElement>('[data-pdf-page="1"]')
    const ro = new ResizeObserver(() => {
      if (active) go(startAt)
    })
    if (first?.parentElement) ro.observe(first.parentElement)
    const timer = window.setTimeout(() => stop(), 2500)
    return () => {
      cancelAnimationFrame(raf)
      window.clearTimeout(timer)
      ro.disconnect()
      for (const e of events) window.removeEventListener(e, stop)
      started.current = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [startAt, total])

  // ページ1つが四角1つ。多い時は1本の線にして、今の位置だけを示す
  const many = total > 40
  return (
    <>
    <div
      className={many ? 'page-squares line' : 'page-squares'}
      aria-hidden="true"
      onClick={(e) => {
        const b = e.currentTarget.getBoundingClientRect()
        const w = many ? b.width : Math.min(b.width, total * 24)
        go(Math.floor(((e.clientX - b.left) / w) * total) + 1)
      }}
    >
      {many ? (
        <i style={{ left: `calc(${(current - 1) / (total - 1)} * (100% - 9px))` }} />
      ) : (
        Array.from({ length: total }, (_, i) => <i key={i} className={i + 1 === current ? 'on' : undefined} />)
      )}
    </div>
    <form
      className="page-jump"
      onSubmit={(e) => {
        e.preventDefault()
        const n = Number(text.replace(/[０-９]/g, (c) => String(c.charCodeAt(0) - 0xfee0)))
        if (Number.isFinite(n) && n >= 1 && n !== current) go(n)
        else setText(String(current))
        setEditing(false)
        ;(document.activeElement as HTMLElement | null)?.blur()
      }}
    >
      <button type="button" onClick={() => go(current - 1)} disabled={current <= 1} aria-label="前のページ">
        <Icon name="chevronLeft" size={20} />
      </button>
      <input
        type="text"
        inputMode="numeric"
        value={text}
        aria-label="ページ番号"
        onFocus={(e) => {
          setEditing(true)
          e.currentTarget.select()
        }}
        enterKeyHint="go"
        onBlur={(e) => {
          // 「移動」ボタンの代わり：入力を終えたら（キーボードを閉じたら）移る
          setEditing(false)
          e.currentTarget.form?.requestSubmit()
        }}
        onChange={(e) => setText(e.target.value)}
      />
      <span className="muted">/ {total}</span>
      <button type="button" onClick={() => go(current + 1)} disabled={current >= total} aria-label="次のページ">
        <Icon name="chevronRight" size={20} />
      </button>
    </form>
    </>
  )
}

// 画面の幅（向きを変えた時も追う）。アプリの本文の幅（最大640 − 左右の余白20×2）に合わせる
function useViewWidth(): number {
  const [w, setW] = useState(calcWidth)
  useEffect(() => {
    const onResize = () => setW(calcWidth())
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])
  return w
}

function calcWidth(): number {
  return Math.max(240, Math.min(window.innerWidth, 640) - 40)
}

// 共有メニューに渡す（印刷アプリなどへ）。共有できない端末ではファイルとして保存
function SaveButton({ file }: { file: File }) {
  const [error, setError] = useState<string | null>(null)
  const url = useMemo(() => URL.createObjectURL(file), [file])
  useEffect(() => () => URL.revokeObjectURL(url), [url])
  const canShare =
    typeof navigator.share === 'function' &&
    (typeof navigator.canShare !== 'function' || navigator.canShare({ files: [file] }))

  async function share() {
    try {
      await navigator.share({ files: [file] })
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') return
      setError('共有できませんでした')
    }
  }

  return canShare ? (
    <button className="primary" onClick={() => void share()}>
      {error ?? '共有・保存'}
    </button>
  ) : (
    <a className="btn primary" href={url} download={file.name}>
      保存
    </a>
  )
}

// 縦横比が分かるまでの仮の値（横長のスライド）
const RATIO = 0.75

function Pages({ pdf, width, ratioKey, onReady, total, offset }: { total: number; offset: number; pdf: PDFDocumentProxy; width: number; ratioKey: string; onReady: () => void }) {
  const [ratio, setRatio] = useState(() => recall<number>(ratioKey) ?? RATIO)
  const pixelRatio = usePdfPixelRatio()
  // 1ページ目の縦横比を、まだ描いていないページの高さの目安にする
  useEffect(() => {
    let cancelled = false
    void pdf.getPage(1 + offset).then((p) => {
      const v = p.getViewport({ scale: 1 })
      if (!cancelled) {
        setRatio(v.height / v.width)
        remember(ratioKey, v.height / v.width)
        onReady()
      }
    })
    return () => {
      cancelled = true
    }
  }, [pdf, ratioKey, onReady])

  return (
    <div>
      {Array.from({ length: total }, (_, i) => (
        <PdfPage offset={offset} key={i + 1} pdf={pdf} n={i + 1} width={width} ratio={ratio} pixelRatio={pixelRatio} />
      ))}
    </div>
  )
}

// 画面から離れたページのキャンバスを解放し、ページの高さはそのまま保つ。
function PdfPage({ pdf, n, width, ratio, pixelRatio, offset }: {
  offset: number
  pdf: PDFDocumentProxy; n: number; width: number; ratio: number; pixelRatio: number
}) {
  const [box, setBox] = useState<HTMLDivElement | null>(null)
  const [canvas, setCanvas] = useState<HTMLCanvasElement | null>(null)
  const [near, setNear] = useState(false)
  const [pageRatio, setPageRatio] = useState<number | null>(null)
  const height = width * (pageRatio ?? ratio)

  useEffect(() => {
    if (!box) return
    const io = new IntersectionObserver(([entry]) => setNear(entry.isIntersecting), { rootMargin: '400px 0px' })
    io.observe(box)
    return () => io.disconnect()
  }, [box])

  useEffect(() => {
    if (!canvas) return
    let cancelled = false
    let task: RenderTask | null = null

    async function draw(c: HTMLCanvasElement) {
      const page = await pdf.getPage(n + offset)
      if (cancelled) return
      const base = page.getViewport({ scale: 1 })
      const layoutHeight = width * base.height / base.width
      // 端末の画素密度を使い、拡大時も1ページあたりのメモリ使用量を抑える。
      const resolution = canvasResolution(pixelRatio, width, layoutHeight)
      const viewport = page.getViewport({ scale: (width / base.width) * resolution })
      c.width = Math.floor(viewport.width)
      c.height = Math.floor(viewport.height)
      setPageRatio(base.height / base.width)
      const ctx = c.getContext('2d')
      if (!ctx) return
      task = page.render({ canvasContext: ctx, viewport })
      await task.promise
    }

    void draw(canvas).catch((error) => {
      if (!cancelled) console.error(error)
    })
    return () => {
      cancelled = true
      task?.cancel()
    }
  }, [canvas, pdf, n, width, pixelRatio])

  // Safariで画面外に出たキャンバスのメモリを早く解放する。
  useEffect(() => {
    if (!canvas) return
    return () => {
      canvas.width = 0
      canvas.height = 0
    }
  }, [canvas])

  return (
    <div
      ref={setBox}
      data-pdf-page={n}
      style={{ height, marginBottom: 8, background: 'var(--paper)' }}
    >
      {near && <canvas ref={setCanvas} aria-label={`PDF の ${n} ページ目`} style={{ display: 'block', width, height }} />}
    </div>
  )
}
