import { useCallback, useEffect, useRef, useState } from 'react'
import type { PDFDocumentProxy, RenderTask } from 'pdfjs-dist'

import Icon from './Icon'
import { openPdf } from './pdfLib'

import { api, type Course, type Material } from './api'
import {
  clampPage,
  isSlideFileName,
  loadSlideState,
  pickDeck,
  saveSlideState,
  setSlidePage,
  type SlideDeck,
  type SlideState,
} from './slideState'
import { Loading } from './ui'

// 教科書を見ながら、授業のスライド（パワーポイント）を重ねて見る枠。
// - 「スライド」ボタンで出す・隠す。隠しても中身は消さず、前の枚数を覚えている（再読み込み後も）
// - 最初に、コースと資料（パワーポイント）を選ぶ。選び直すことも、別の資料へ切り替えることもできる
export function useSlideState(): [SlideState, (update: (s: SlideState) => SlideState) => void] {
  const [state, setState] = useState<SlideState>(() => loadSlideState())
  const update = useCallback((fn: (s: SlideState) => SlideState) => {
    setState((prev) => {
      const next = fn(prev)
      if (next !== prev) saveSlideState(next)
      return next
    })
  }, [])
  return [state, update]
}

type Props = {
  state: SlideState
  update: (fn: (s: SlideState) => SlideState) => void
}

export function SlideToggleButton({ state, update }: Props) {
  return (
    <button
      type="button"
      className="small"
      aria-pressed={state.open}
      onClick={() => update((s) => ({ ...s, open: !s.open }))}
    >
      授業スライド
    </button>
  )
}

// 画面の下に重ねる高さ（教科書の本文がその分だけ下に隠れないよう、呼び出し側が余白を取る）
export const SLIDE_PANEL_VH = 46

export default function SlideOverlay({ state, update }: Props) {
  // 一度も開いていない間は、何も読み込まない（教科書を開くだけの時に通信しない）
  const [everOpened, setEverOpened] = useState(state.open)
  const [choosing, setChoosing] = useState(false)
  useEffect(() => {
    if (state.open) setEverOpened(true)
  }, [state.open])

  useEffect(() => {
    document.documentElement.style.setProperty('--slide-h', state.open ? `min(${SLIDE_PANEL_VH}vh, 420px)` : '0px')
    return () => {
      document.documentElement.style.removeProperty('--slide-h')
    }
  }, [state.open])

  if (!everOpened) return null
  const showPicker = choosing || !state.deck
  return (
    <>
      {state.open && <div className="slide-space" aria-hidden="true" />}
      <section className="slide-overlay" hidden={!state.open} aria-label="授業のスライド">
        {showPicker ? (
          <DeckPicker
            current={state.deck}
            onPick={(deck) => {
              update((s) => pickDeck(s, deck))
              setChoosing(false)
            }}
            onCancel={state.deck ? () => setChoosing(false) : undefined}
            onHide={() => update((s) => ({ ...s, open: false }))}
          />
        ) : (
          <SlideViewer
            key={state.deck!.fileId}
            deck={state.deck!}
            savedPage={state.pages[String(state.deck!.fileId)]}
            onPage={(page) => update((s) => setSlidePage(s, state.deck!.fileId, page))}
            onChange={() => setChoosing(true)}
            onHide={() => update((s) => ({ ...s, open: false }))}
          />
        )}
      </section>
    </>
  )
}

function DeckPicker({ current, onPick, onCancel, onHide }: {
  current: SlideDeck | null
  onPick: (deck: SlideDeck) => void
  onCancel?: () => void
  onHide: () => void
}) {
  const [courses, setCourses] = useState<Course[] | null>(null)
  const [courseId, setCourseId] = useState<number | null>(current?.courseId ?? null)
  const [files, setFiles] = useState<Material[] | null>(null)
  const [reason, setReason] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    api
      .courses()
      .then((cs) => {
        if (cancelled) return
        const mine = cs.filter((c) => c.selected).sort((a, b) => Number(b.is_current) - Number(a.is_current))
        setCourses(mine)
        setCourseId((id) => id ?? mine[0]?.id ?? null)
      })
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : '読み込めませんでした'))
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (courseId === null) return
    let cancelled = false
    setFiles(null)
    setReason(null)
    api
      .materials(courseId)
      .then((m) => {
        if (cancelled) return
        if (!m.available) setReason(m.reason ?? '資料を読めませんでした')
        // モジュール（講義ごと、新しい順）の並びのまま、パワーポイントだけ
        const seen = new Set<number>()
        const list: Material[] = []
        for (const g of m.groups) {
          for (const f of g.files) {
            if (isSlideFileName(f.name) && !f.locked && !seen.has(f.id)) {
              seen.add(f.id)
              list.push(f)
            }
          }
        }
        setFiles(list)
      })
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : '資料を読めませんでした'))
    return () => {
      cancelled = true
    }
  }, [courseId])

  return (
    <div className="slide-body">
      <div className="slide-bar">
        <strong className="one-line">開くスライドを選ぶ</strong>
        {onCancel && <button type="button" onClick={onCancel}>戻る</button>}
        <button type="button" onClick={onHide}>隠す</button>
      </div>
      {error && <div className="error">{error}</div>}
      {courses === null && !error && <Loading />}
      {courses !== null && courses.length === 0 && <p className="muted">受講するコースを選ぶと、ここに出ます。</p>}
      {courses !== null && courses.length > 0 && (
        <select
          aria-label="コース"
          value={courseId ?? ''}
          onChange={(e) => setCourseId(Number(e.target.value))}
        >
          {courses.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
      )}
      {reason && <p className="muted">{reason}</p>}
      {courseId !== null && files === null && !reason && !error && <Loading />}
      {files !== null && files.length === 0 && !reason && (
        <p className="muted">このコースに、開けるパワーポイントはまだありません。</p>
      )}
      {files?.map((f) => (
        <button
          key={f.id}
          type="button"
          className="slide-pick"
          aria-current={current?.fileId === f.id}
          onClick={() => onPick({ courseId: courseId!, fileId: f.id, name: f.name })}
        >
          {f.name}
        </button>
      ))}
    </div>
  )
}

function SlideViewer({ deck, savedPage, onPage, onChange, onHide }: {
  deck: SlideDeck
  savedPage: number | undefined
  onPage: (page: number) => void
  onChange: () => void
  onHide: () => void
}) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [page, setPage] = useState(() => savedPage ?? 1)
  const [text, setText] = useState(String(savedPage ?? 1))
  const [editing, setEditing] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let doc: PDFDocumentProxy | null = null
    setPdf(null)
    setError(null)
    void (async () => {
      try {
        const file = await api.downloadSlides(deck.fileId, deck.name, controller.signal)
        doc = await openPdf({ data: new Uint8Array(await file.arrayBuffer()) }).promise
        if (controller.signal.aborted) {
          void doc.destroy()
          return
        }
        setPdf(doc)
        setPage((p) => clampPage(p, doc!.numPages))
      } catch (e) {
        if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'スライドを開けませんでした')
      }
    })()
    return () => {
      controller.abort()
      if (doc) void doc.destroy()
    }
  }, [deck.fileId, deck.name, attempt])

  const total = pdf?.numPages ?? 0
  const go = useCallback(
    (n: number) => {
      if (!total) return
      const next = clampPage(n, total)
      setPage(next)
      onPage(next)
    },
    [total, onPage],
  )
  useEffect(() => {
    if (!editing) setText(String(page))
  }, [page, editing])

  const touch = useRef<{ x: number; y: number } | null>(null)

  return (
    <div className="slide-body">
      <div className="slide-bar">
        <strong className="one-line" title={deck.name}>{deck.name}</strong>
        <button type="button" onClick={onChange}>資料を変える</button>
        <button type="button" onClick={onHide}>隠す</button>
      </div>
      {error && (
        <div className="error" role="alert">
          {error}
          <button type="button" onClick={() => setAttempt((a) => a + 1)}>もう一度</button>
        </div>
      )}
      {!pdf && !error && (
        <>
          <Loading />
          <p className="muted">初めて開く資料は、変換に少し時間がかかります。</p>
        </>
      )}
      {pdf && (
        <>
          <form
            className="slide-nav"
            onSubmit={(e) => {
              e.preventDefault()
              const n = Number(text.replace(/[０-９]/g, (c) => String(c.charCodeAt(0) - 0xfee0)))
              if (Number.isFinite(n)) go(n)
              setEditing(false)
              ;(document.activeElement as HTMLElement | null)?.blur()
            }}
          >
            <button type="button" onClick={() => go(page - 1)} disabled={page <= 1} aria-label="前のスライド">
              <Icon name="chevronLeft" size={20} />
            </button>
            <input
              type="text"
              inputMode="numeric"
              value={text}
              aria-label="スライドの番号"
              onFocus={(e) => {
                setEditing(true)
                e.currentTarget.select()
              }}
              onBlur={() => setEditing(false)}
              onChange={(e) => setText(e.target.value)}
            />
            <span className="muted">/ {total} 枚</span>
            <button type="submit">移動</button>
            <button type="button" onClick={() => go(page + 1)} disabled={page >= total} aria-label="次のスライド">
              <Icon name="chevronRight" size={20} />
            </button>
          </form>
          <div
            className="slide-stage"
            onTouchStart={(e) => {
              const t = e.touches[0]
              touch.current = { x: t.clientX, y: t.clientY }
            }}
            onTouchEnd={(e) => {
              const start = touch.current
              touch.current = null
              if (!start) return
              const t = e.changedTouches[0]
              const dx = t.clientX - start.x
              const dy = t.clientY - start.y
              // 横にはっきり動かした時だけめくる（縦のスクロールや拡大は邪魔しない）
              if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) go(page + (dx < 0 ? 1 : -1))
            }}
          >
            <SlideCanvas pdf={pdf} page={page} />
          </div>
        </>
      )}
    </div>
  )
}

function SlideCanvas({ pdf, page }: { pdf: PDFDocumentProxy; page: number }) {
  const box = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const [width, setWidth] = useState(0)

  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  useEffect(() => {
    const c = canvas.current
    if (!c || width < 50) return
    let cancelled = false
    let task: RenderTask | null = null
    void (async () => {
      const p = await pdf.getPage(page)
      if (cancelled) return
      const base = p.getViewport({ scale: 1 })
      const ratio = Math.min(window.devicePixelRatio || 1, 2.5)
      const viewport = p.getViewport({ scale: (width / base.width) * ratio })
      c.width = Math.floor(viewport.width)
      c.height = Math.floor(viewport.height)
      c.style.width = `${width}px`
      c.style.height = `${Math.floor((width * base.height) / base.width)}px`
      const ctx = c.getContext('2d')
      if (!ctx) return
      task = p.render({ canvasContext: ctx, viewport })
      await task.promise
    })().catch((e) => {
      if (!cancelled) console.error(e)
    })
    return () => {
      cancelled = true
      task?.cancel()
    }
  }, [pdf, page, width])

  return (
    <div ref={box} className="slide-canvas-box">
      <canvas ref={canvas} aria-label={`スライド ${page} 枚目`} />
    </div>
  )
}
