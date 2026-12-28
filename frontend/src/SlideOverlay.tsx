import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import type { PDFDocumentProxy, RenderTask } from 'pdfjs-dist'

import { api, type Course, type Material } from './api'
import { lessonLocked, slideCache, slideDeck } from './slideCache'
import Icon from './Icon'
import { openPdf } from './pdfLib'
import { canvasResolution, usePdfPixelRatio } from './pdfPixelRatio'
import {
  clampPage,
  guessCourse,
  isSlideFileName,
  isSlidePdf,
  loadSlideState,
  parsePageInput,
  pickDeck,
  saveSlideState,
  setSlidePage,
  slideScale,
  type SlideDeck,
  type SlideState,
} from './slideState'
import { LoadError, Loading } from './ui'

// 教科書を見ながら、授業資料（PDF・PowerPoint）を重ねて見る枠。
// - 下の帯の「授業資料」で出す・隠す。隠しても中身は消さず、前の枚数を覚えている（再読み込み後も）
// - 最初に、コースと資料（PDF・PowerPoint）を選ぶ。資料の名前を押すと、いつでも選び直せる
// - どの資料を出していたかは、教科書ごとに覚える
export function useSlideState(book: string): [SlideState, (update: (s: SlideState) => SlideState) => void] {
  const [state, setState] = useState<SlideState>(() => loadSlideState(book))
  const update = useCallback(
    (fn: (s: SlideState) => SlideState) => {
      setState((prev) => {
        const next = fn(prev)
        if (next !== prev) saveSlideState(book, next)
        return next
      })
    },
    [book],
  )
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
      授業資料
    </button>
  )
}

// スライドの枠の中の操作か（教科書を動かした操作と区別する）
export function isInSlides(e: Event): boolean {
  return e.target instanceof Element && e.target.closest('.slide-overlay') !== null
}

export default function SlideOverlay({ bookName, state, update }: Props & { bookName: string }) {
  // 一度も開いていない間は、何も読み込まない（教科書を開くだけの時に通信しない）
  const [everOpened, setEverOpened] = useState(state.open)
  const [choosing, setChoosing] = useState(false)
  const panel = useRef<HTMLElement>(null)
  useEffect(() => {
    if (state.open) setEverOpened(true)
  }, [state.open])

  // 枠の高さは中身で変わる。教科書の最後まで読めるように、同じ高さの余白を取る（解答の枠もその上に置く）
  useLayoutEffect(() => {
    const el = panel.current
    if (!el) return
    const root = document.documentElement.style
    const ro = new ResizeObserver(() => root.setProperty('--slide-h', el.offsetHeight ? `${el.offsetHeight + 8}px` : '0px'))
    ro.observe(el)
    return () => {
      ro.disconnect()
      root.removeProperty('--slide-h')
    }
  }, [everOpened])

  const deck = state.deck
  // 旧版の記録には版の情報がない。初回だけ一覧で補ってから取得する。
  const [legacyFallback, setLegacyFallback] = useState(false)
  useEffect(() => {
    if (!state.open || !deck) return
    let cancelled = false
    void api.materials(deck.courseId).then(list => {
      if (cancelled) return
      if (!list.available && !list.groups.length) {
        setLegacyFallback(true)
        return
      }
      const file = list.groups.flatMap(g => g.files).find(f => f.id === deck.fileId)
      if (!file || !(isSlidePdf(file) || isSlideFileName(file.name)) ||
          lessonLocked(file)) {
        void slideCache(deck).then(cache => cache?.save())
        update(s => s.deck === deck ? { ...s, deck: null } : s)
        return
      }
      const fresh = slideDeck(deck.courseId, file)
      if (fresh.version !== deck.version) update(s => s.deck === deck ? pickDeck(s, fresh) : s)
    }).catch(() => {
      if (!cancelled && !deck.version) setLegacyFallback(true)
    })
    return () => { cancelled = true }
  }, [state.open, deck, update])

  if (!everOpened) return null
  return (
    <>
      <div className="slide-space" aria-hidden="true" />
      <section ref={panel} className="slide-overlay" hidden={!state.open} aria-label="授業資料">
        {(choosing || !deck) && (
          <DeckPicker
            bookName={bookName}
            current={deck}
            pages={state.pages}
            onPick={(picked) => {
              update((s) => pickDeck(s, picked))
              setChoosing(false)
            }}
            onCancel={deck ? () => setChoosing(false) : undefined}
          />
        )}
        {/* 選んでいる間も消さない（「やめる」で戻った時に、取り直さない） */}
        {deck && !deck.version && !legacyFallback && <Loading />}
        {deck && (deck.version || legacyFallback) && (
          <div hidden={choosing}>
            <SlideViewer
              key={deck.fileId}
              deck={deck}
              savedPage={state.pages[String(deck.fileId)]}
              onPage={(page) => update((s) => setSlidePage(s, deck.fileId, page))}
              onChange={() => setChoosing(true)}
            />
          </div>
        )}
      </section>
    </>
  )
}

const messageOf = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

function DeckPicker({ bookName, current, pages, onPick, onCancel }: {
  bookName: string
  current: SlideDeck | null
  pages: Record<string, number>
  onPick: (deck: SlideDeck) => void
  onCancel?: () => void
}) {
  const [courses, setCourses] = useState<Course[] | null>(null)
  const [courseId, setCourseId] = useState<number | null>(current?.courseId ?? null)
  const [groups, setGroups] = useState<{ name: string; files: Material[] }[] | null>(null)
  const [reason, setReason] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    api
      .courses()
      .then((cs) => {
        if (cancelled) return
        const mine = cs.filter((c) => c.selected).sort((a, b) => Number(b.is_current) - Number(a.is_current))
        setCourses(mine)
        // 前に選んだコースを外していたら、選び直す
        setCourseId((id) => (mine.some((c) => c.id === id) ? id : (guessCourse(bookName, mine)?.id ?? null)))
      })
      .catch((e) => !cancelled && setError(messageOf(e, '読み込めませんでした')))
    return () => {
      cancelled = true
    }
  }, [attempt, bookName])

  useEffect(() => {
    if (courseId === null) return
    let cancelled = false
    setGroups(null)
    setReason(null)
    setError(null)
    api
      .materials(courseId)
      .then((m) => {
        if (cancelled) return
        if (!m.available) setReason(m.reason ?? '資料を読めませんでした')
        // モジュール（講義ごと、新しい順）の並びのまま、PDF・PowerPointだけ
        const seen = new Set<number>()
        setGroups(
          m.groups
            .map((g) => ({
              name: g.name,
              files: g.files.filter((f) => (isSlidePdf(f) || isSlideFileName(f.name)) && !seen.has(f.id) && seen.add(f.id)),
            }))
            .filter((g) => g.files.length > 0),
        )
      })
      .catch((e) => !cancelled && setError(messageOf(e, '資料を読めませんでした')))
    return () => {
      cancelled = true
    }
  }, [courseId, attempt])

  return (
    <div className="slide-body slide-picker">
      <div className="slide-bar">
        <strong className="one-line">開く資料を選ぶ</strong>
        {onCancel && <button type="button" className="small" onClick={onCancel}>やめる</button>}
      </div>
      {courses !== null && courses.length === 0 && <p className="muted">受講しているコースがまだありません。</p>}
      {courses !== null && courses.length > 0 && (
        <select aria-label="コース" value={courseId ?? ''} onChange={(e) => setCourseId(Number(e.target.value))}>
          {courses.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
      )}
      {error && <LoadError message={error} onRetry={() => { setError(null); setAttempt((n) => n + 1) }} />}
      {reason && <p className="muted">{reason}</p>}
      {!error && !reason && (courses === null || (courseId !== null && groups === null)) && <Loading />}
      {groups !== null && groups.length === 0 && !reason && (
        <p className="muted">このコースに、PDF・PowerPointはまだありません。</p>
      )}
      {groups?.map((g, i) => (
        <section key={i} className="slide-group">
          <h3>{g.name}</h3>
          {g.files.map((f) => {
            const page = pages[String(f.id)]
            const locked = lessonLocked(f)
            return (
              <button
                key={f.id}
                type="button"
                className="slide-pick"
                aria-current={current?.fileId === f.id}
                disabled={locked}
                onClick={() => onPick(slideDeck(courseId!, f))}
              >
                <span>{f.name}</span>
                {locked ? <small>先生がロック中</small> : page ? <small>前回 {page}枚目</small> : null}
              </button>
            )
          })}
        </section>
      ))}
    </div>
  )
}

function SlideViewer({ deck, savedPage, onPage, onChange }: {
  deck: SlideDeck
  savedPage: number | undefined
  onPage: (page: number) => void
  onChange: () => void
}) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [converting, setConverting] = useState(false)
  const [page, setPage] = useState(() => savedPage ?? 1)
  const [large, setLarge] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let doc: PDFDocumentProxy | null = null
    setPdf(null)
    setError(null)
    setConverting(false)
    void (async () => {
      const cache = await slideCache(deck)
      try {
        if (controller.signal.aborted) return
        const file = cache?.blob ?? (deck.pdf
          ? deck.backupId
            ? await api.downloadBackup(deck.backupId, deck.name, controller.signal)
            : await api.downloadMaterial(deck.fileId, deck.name, controller.signal)
          : await api.downloadSlides(deck.fileId, deck.name, controller.signal, () => setConverting(true)))
        doc = await openPdf({ data: new Uint8Array(await file.arrayBuffer()) }).promise
        if (controller.signal.aborted) {
          void doc.destroy()
          return
        }
        if (!cache?.blob) void cache?.save(file)
        setPdf(doc)
        setPage((p) => clampPage(p, doc!.numPages))
      } catch (e) {
        if (controller.signal.aborted) return
        if (cache?.blob) await cache.save()
        if (!controller.signal.aborted) setError(messageOf(e, '資料を開けませんでした'))
      }
    })()
    return () => {
      controller.abort()
      if (doc) void doc.destroy()
    }
  }, [deck, attempt])

  const total = pdf?.numPages ?? 0
  function go(n: number) {
    if (!total) return
    const next = clampPage(n, total)
    setPage(next)
    onPage(next)
  }

  const stage = useRef<HTMLDivElement>(null)
  // 前のスライドで下や右へ動かしていても、次のスライドは左上から見せる
  useEffect(() => {
    stage.current?.scrollTo(0, 0)
  }, [page])

  const touch = useRef<{ x: number; y: number } | null>(null)

  return (
    <div
      className="slide-body"
      onKeyDown={(e) => {
        if (e.target instanceof HTMLInputElement) return
        if (e.key === 'ArrowLeft') go(page - 1)
        else if (e.key === 'ArrowRight') go(page + 1)
      }}
    >
      <div className="slide-bar">
        <button type="button" className="slide-name" title={deck.name} aria-label={`資料を変える（今は ${deck.name}）`} onClick={onChange}>
          <span>{deck.name}</span>
          <Icon name="chevronDown" size={16} />
        </button>
        {pdf && (
          <>
            <SlideJump page={page} total={total} go={go} />
            <button
              type="button"
              className="icon-btn"
              aria-pressed={large}
              aria-label="スライドを大きくする"
              onClick={() => setLarge((v) => !v)}
            >
              <Icon name={large ? 'shrink' : 'expand'} size={20} />
            </button>
          </>
        )}
      </div>
      {error && <LoadError message={error} onRetry={() => setAttempt((a) => a + 1)} />}
      {!pdf && !error && (
        <>
          <Loading />
          {converting && (
            <p className="muted" role="status">
              初めて開く資料なので、変換しています。数分かかることがあります。教科書を見ながら待てます。
            </p>
          )}
        </>
      )}
      {pdf && (
        <div
          ref={stage}
          className="slide-stage"
          tabIndex={0}
          role="group"
          aria-label="スライド"
          onTouchStart={(e) => {
            // 2本指（拡大）は、めくる操作にしない
            touch.current = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null
          }}
          onTouchCancel={() => {
            touch.current = null
          }}
          onTouchEnd={(e) => {
            const start = touch.current
            touch.current = null
            const el = e.currentTarget
            // 広げて見ている間の横の動きは、見る場所をずらす操作
            if (!start || el.scrollWidth > el.clientWidth + 1 || (window.visualViewport?.scale ?? 1) > 1.05) return
            const dx = e.changedTouches[0].clientX - start.x
            const dy = e.changedTouches[0].clientY - start.y
            // 横にはっきり動かした時だけめくる（縦のスクロールは邪魔しない）
            if (Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy) * 1.5) go(page + (dx < 0 ? 1 : -1))
          }}
        >
          <SlideCanvas pdf={pdf} page={page} large={large} />
        </div>
      )}
    </div>
  )
}

// 前・次と、枚数を打って移る欄。入力を終えたら（キーボードを閉じたら）移る
function SlideJump({ page, total, go }: { page: number; total: number; go: (n: number) => void }) {
  const [draft, setDraft] = useState<string | null>(null)
  return (
    <form
      className="page-jump"
      onSubmit={(e) => {
        e.preventDefault()
        const n = parsePageInput(draft ?? '')
        setDraft(null)
        if (n !== null && n !== page) go(n)
        ;(document.activeElement as HTMLElement | null)?.blur()
      }}
    >
      <button type="button" onClick={() => go(page - 1)} disabled={page <= 1} aria-label="前のスライド">
        <Icon name="chevronLeft" size={20} />
      </button>
      <input
        type="text"
        inputMode="numeric"
        enterKeyHint="go"
        value={draft ?? String(page)}
        aria-label={`スライドの番号（全${total}枚）`}
        onFocus={(e) => e.currentTarget.select()}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={(e) => {
          if (draft !== null) e.currentTarget.form?.requestSubmit()
        }}
      />
      <span className="muted">/ {total}</span>
      <button type="button" onClick={() => go(page + 1)} disabled={page >= total} aria-label="次のスライド">
        <Icon name="chevronRight" size={20} />
      </button>
    </form>
  )
}

// スライドを置ける広さ。横は枠の幅、縦は画面の高さから決める（枠の高さは、スライドに合わせて縮む）
function useStageBox(canvas: RefObject<HTMLElement>, large: boolean): { w: number; h: number } | null {
  const [box, setBox] = useState<{ w: number; h: number } | null>(null)
  useLayoutEffect(() => {
    // 親（.slide-stage）の ref は、この時点ではまだ入っていないので、中の canvas からたどる
    const el = canvas.current?.parentElement
    if (!el) return
    const measure = () => {
      const w = el.clientWidth
      if (w < 50) return // 隠している間
      const screen = window.innerHeight
      const header = document.querySelector('header.top')?.getBoundingClientRect().height ?? 0
      const bar = document.querySelector('.pdf-bar')?.getBoundingClientRect().height ?? 0
      const panel = el.closest('.slide-overlay')
      // 枠の中で、スライド以外が使う高さ（操作の段・余白・枠線）
      const other = panel ? panel.getBoundingClientRect().height - el.getBoundingClientRect().height : 0
      const most = screen - header - bar - 16
      const share = screen < 500 ? 0.62 : 0.46
      const h = Math.floor((large ? most : Math.min(most, screen * share, 420)) - other)
      setBox((b) => (b && b.w === w && b.h === h ? b : { w, h: Math.max(80, h) }))
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    window.addEventListener('resize', measure)
    return () => {
      ro.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [canvas, large])
  return box
}

function SlideCanvas({ pdf, page, large }: {
  pdf: PDFDocumentProxy
  page: number
  large: boolean
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const box = useStageBox(canvas, large)
  const pixelRatio = usePdfPixelRatio()
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    const c = canvas.current
    if (!c || !box) return
    let cancelled = false
    let task: RenderTask | null = null
    setFailed(false)
    void (async () => {
      const p = await pdf.getPage(page)
      if (cancelled) return
      const base = p.getViewport({ scale: 1 })
      const scale = slideScale({ w: base.width, h: base.height }, box, large)
      const width = Math.floor(base.width * scale)
      const height = Math.floor(base.height * scale)
      const viewport = p.getViewport({ scale: scale * canvasResolution(pixelRatio, width, height) })
      // 裏で描き終えてから差し替える（めくるたびに白く光らないように）
      const next = document.createElement('canvas')
      next.width = Math.floor(viewport.width)
      next.height = Math.floor(viewport.height)
      const ctx = next.getContext('2d')
      if (!ctx) return
      task = p.render({ canvasContext: ctx, viewport })
      await task.promise
      if (cancelled) return
      c.width = next.width
      c.height = next.height
      c.style.width = `${width}px`
      c.style.height = `${height}px`
      c.getContext('2d')?.drawImage(next, 0, 0)
      next.width = 0
      next.height = 0
    })().catch((e) => {
      if (cancelled) return
      console.error(e)
      setFailed(true)
    })
    return () => {
      cancelled = true
      task?.cancel()
    }
  }, [pdf, page, box, large, pixelRatio])

  return (
    <>
      {failed && <p className="muted" role="alert">このスライドを表示できませんでした。前後のスライドへは移れます。</p>}
      <canvas ref={canvas} role="img" aria-label={`スライド ${page} 枚目`} />
    </>
  )
}
