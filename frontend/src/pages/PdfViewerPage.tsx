import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import * as pdfjsLib from 'pdfjs-dist'
import type { PDFDocumentProxy, RenderTask } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.js?url'

import { api } from './../api'

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

// 授業資料の PDF（解答表示版・Canvas の資料・バックアップ）を、アプリの中で開く画面。
// ?k= で取り出し元を選ぶ（なければ解答表示版）。
// ホーム画面のアプリは、PDF を直接開くと戻るボタンがなく戻れなくなる（iPhone）ので、
// 上に「← 戻る」の帯を付けて、PDF.js でページごとに描く。
export default function PdfViewerPage() {
  const { id } = useParams()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const name = params.get('n') ?? '資料.pdf'
  const kind = params.get('k')
  const [file, setFile] = useState<File | null>(null)
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null)
  const [error, setError] = useState<string | null>(null)
  const width = useViewWidth()

  useEffect(() => {
    let cancelled = false
    let doc: PDFDocumentProxy | null = null
    void (async () => {
      try {
        if (kind === 'textbook') {
          // 大きな PDF は丸ごと読まず、必要なページだけサーバーから取る（Range 要求）
          doc = await pdfjsLib.getDocument({
            url: api.textbookUrl(name),
            withCredentials: true,
            // 2MB ずつ（1ページの画像が約1MBなので、1ページ1〜2回で済む）、見るページの分だけ取る。先読み（全体の取得）と、小刻みの大量の要求はしない
            rangeChunkSize: 2 * 1024 * 1024,
            disableAutoFetch: true,
            disableStream: true,
          }).promise
          if (cancelled) {
            void doc.destroy()
            return
          }
          setPdf(doc)
          return
        }
        const get =
          kind === 'material' ? api.downloadMaterial : kind === 'backup' ? api.downloadBackup : api.downloadUnblocked
        const f = await get(Number(id), name)
        if (cancelled) return
        setFile(f)
        doc = await pdfjsLib.getDocument({ data: new Uint8Array(await f.arrayBuffer()) }).promise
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
  }, [id, name, kind])

  function back() {
    // 履歴がなければ（直接開いた時）資料の一覧へ
    if (window.history.length > 1) navigate(-1)
    else navigate('/materials', { replace: true })
  }

  return (
    <>
      <header className="top" style={{ flexWrap: 'wrap' }}>
        <button onClick={back}>← 戻る</button>
        <h1 style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{name}</h1>
        {file && <SaveButton file={file} />}
        {kind === 'textbook' && (
          <a className="btn" href={api.textbookUrl(name)} download={`${name}.pdf`}>
            保存
          </a>
        )}
        {pdf && pdf.numPages > 1 && <PageJump total={pdf.numPages} />}
      </header>
      {error && <div className="error">{error}</div>}
      {!pdf && !error && <p className="muted">読み込み中…</p>}
      {pdf && <Pages pdf={pdf} width={width} />}
    </>
  )
}

// ページ指定で移動する（ページ数の多い PDF 用）。今見ているページも出す。
// 各ページの箱に data-pdf-page を付けてあるので、そこへスクロールする
function PageJump({ total }: { total: number }) {
  const [current, setCurrent] = useState(1)
  const [text, setText] = useState('1')
  const [editing, setEditing] = useState(false)

  // スクロールに合わせて「今見ているページ」を更新（入力中は触らない）
  useEffect(() => {
    let raf = 0
    const update = () => {
      raf = 0
      const header = document.querySelector('header.top')
      const top = (header?.getBoundingClientRect().bottom ?? 0) + 8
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
    window.addEventListener('scroll', onScroll, { passive: true })
    update()
    return () => {
      window.removeEventListener('scroll', onScroll)
      if (raf) cancelAnimationFrame(raf)
    }
  }, [total])

  useEffect(() => {
    if (!editing) setText(String(current))
  }, [current, editing])

  function go(n: number) {
    const page = Math.min(total, Math.max(1, Math.round(n)))
    const el = document.querySelector<HTMLElement>(`[data-pdf-page="${page}"]`)
    if (!el) return
    const header = document.querySelector('header.top')
    const offset = (header?.getBoundingClientRect().height ?? 0) + 4
    window.scrollTo({ top: window.scrollY + el.getBoundingClientRect().top - offset })
    setCurrent(page)
    setText(String(page))
  }

  return (
    <form
      style={{ flexBasis: '100%', display: 'flex', alignItems: 'center', gap: 8 }}
      onSubmit={(e) => {
        e.preventDefault()
        const n = Number(text.replace(/[０-９]/g, (c) => String(c.charCodeAt(0) - 0xfee0)))
        if (Number.isFinite(n)) go(n)
        setEditing(false)
        ;(document.activeElement as HTMLElement | null)?.blur()
      }}
    >
      <button type="button" onClick={() => go(current - 1)} disabled={current <= 1} aria-label="前のページ">
        ‹
      </button>
      <input
        type="text"
        inputMode="numeric"
        value={text}
        aria-label="ページ番号"
        style={{ width: 64, textAlign: 'center' }}
        onFocus={(e) => {
          setEditing(true)
          e.currentTarget.select()
        }}
        onBlur={() => setEditing(false)}
        onChange={(e) => setText(e.target.value)}
      />
      <span className="muted">/ {total} ページ</span>
      <button type="submit">移動</button>
      <button type="button" onClick={() => go(current + 1)} disabled={current >= total} aria-label="次のページ">
        ›
      </button>
    </form>
  )
}

// 画面の幅（向きを変えた時も追う）。アプリの本文の幅（最大720 − 左右の余白16×2）に合わせる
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
  return Math.max(240, Math.min(window.innerWidth, 720) - 32)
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

function Pages({ pdf, width }: { pdf: PDFDocumentProxy; width: number }) {
  const [ratio, setRatio] = useState(0.75)
  // 1ページ目の縦横比を、まだ描いていないページの高さの目安にする
  useEffect(() => {
    let cancelled = false
    void pdf.getPage(1).then((p) => {
      const v = p.getViewport({ scale: 1 })
      if (!cancelled) setRatio(v.height / v.width)
    })
    return () => {
      cancelled = true
    }
  }, [pdf])

  return (
    <div>
      {Array.from({ length: pdf.numPages }, (_, i) => (
        <PdfPage key={i + 1} pdf={pdf} n={i + 1} width={width} ratio={ratio} />
      ))}
    </div>
  )
}

// 画面に近づいたページだけ描く（全ページを一度に描くとスマホのメモリが足りなくなる）
function PdfPage({ pdf, n, width, ratio }: { pdf: PDFDocumentProxy; n: number; width: number; ratio: number }) {
  const [box, setBox] = useState<HTMLDivElement | null>(null)
  const [canvas, setCanvas] = useState<HTMLCanvasElement | null>(null)
  const [height, setHeight] = useState<number | null>(null)

  useEffect(() => {
    if (!box || !canvas) return
    let cancelled = false
    let task: RenderTask | null = null

    async function draw(c: HTMLCanvasElement) {
      const page = await pdf.getPage(n)
      if (cancelled) return
      const base = page.getViewport({ scale: 1 })
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      const viewport = page.getViewport({ scale: (width / base.width) * dpr })
      c.width = Math.floor(viewport.width)
      c.height = Math.floor(viewport.height)
      c.style.width = `${width}px`
      c.style.height = `${viewport.height / dpr}px`
      setHeight(viewport.height / dpr)
      const ctx = c.getContext('2d')
      if (!ctx) return
      task = page.render({ canvasContext: ctx, viewport })
      try {
        await task.promise
      } catch {
        // 画面を離れた時の中断
      }
    }

    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          io.disconnect()
          void draw(canvas)
        }
      },
      { rootMargin: '900px 0px' },
    )
    io.observe(box)
    return () => {
      cancelled = true
      io.disconnect()
      task?.cancel()
    }
  }, [box, canvas, pdf, n, width])

  return (
    <div
      ref={setBox}
      data-pdf-page={n}
      style={{ minHeight: height ?? Math.round(width * ratio), marginBottom: 8, background: 'var(--paper)' }}
    >
      <canvas ref={setCanvas} aria-label={`PDF の ${n} ページ目`} style={{ display: 'block' }} />
    </div>
  )
}
