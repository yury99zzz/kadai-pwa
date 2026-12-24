import { useLayoutEffect, useRef, useState, type PointerEvent, type ReactNode } from 'react'
import { flushSync } from 'react-dom'

import { quietChange } from './motion'

// 指についてくる送り。左右になぞると、前後の画面が指と一緒に動き、離すと近いほうへ収まる。
//
// ・縦に動かし始めたら何もしない（ふつうに送れる）。画面の両端から始めた時は、端末の「戻る」に任せる
// ・前後の画面は、横になぞり始めた時だけ描く
// ・離した瞬間に日付を確定し、残りの距離だけを滑らせる。途中でまた触れば、すぐ次を送れる
// ・動かすのは transform だけ
const EDGE = 24
const LOCK = 8

type Drag = { id: number; x: number; y: number; from: number; on: boolean; past: [number, number][] }
type Side = { gap: number }

const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches

export default function Pager({ pageKey, page, onStep }: {
  /** その画面を表す鍵（日付など）。同じ鍵の画面は、送った後もそのまま使い回す */
  pageKey: (n: number) => string
  page: (n: number) => ReactNode
  onStep: (n: number) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const [live, setLive] = useState(false)
  const drag = useRef<Drag | null>(null)
  const moved = useRef(false)
  const x = useRef(0)
  const sides = useRef<Record<string, Side>>({})
  const run = useRef<Animation[]>([])

  const part = (n: number) => box.current?.querySelector<HTMLElement>(`:scope > [data-page="${n}"]`) ?? null
  const width = () => box.current?.getBoundingClientRect().width ?? innerWidth
  // 画面と画面の間は、左右の余白の分だけ空ける
  const stride = () => width() + 40
  const below = () => {
    const out: HTMLElement[] = []
    for (let e = box.current?.nextElementSibling; e; e = e.nextElementSibling) if (e instanceof HTMLElement && getComputedStyle(e).position !== 'fixed') out.push(e)
    return out
  }

  /** 前後の画面を、今の画面と同じ高さから始まるように置き、丈の差を測る */
  function align(): void {
    const mid = part(0)
    if (!mid) return
    const span = (p: HTMLElement) => {
      const a = p.firstElementChild?.getBoundingClientRect()
      const b = p.lastElementChild?.getBoundingClientRect()
      return a && b ? { top: a.top, height: b.bottom - a.top } : { top: p.getBoundingClientRect().top, height: 0 }
    }
    const m = span(mid)
    sides.current = {}
    for (const n of [-1, 1]) {
      const p = part(n)
      if (!p) continue
      p.style.top = '0px'
      const s = span(p)
      p.style.top = `${(m.top - s.top).toFixed(2)}px`
      sides.current[n] = { gap: s.height - m.height }
    }
  }

  /** 横に dx 動いている時、下に続く物がどれだけ下がっているか（隣の丈に合わせて動かす） */
  const drop = (dx: number) => (sides.current[dx < 0 ? 1 : -1]?.gap ?? 0) * Math.min(1, Math.abs(dx) / stride())

  function put(dx: number): void {
    x.current = dx
    if (box.current) box.current.style.transform = dx ? `translateX(${dx.toFixed(2)}px)` : ''
    const d = drop(dx)
    for (const e of below()) e.style.transform = d ? `translateY(${d.toFixed(2)}px)` : ''
  }

  function rest(): void {
    for (const a of run.current) a.cancel()
    run.current = []
    put(0)
  }

  useLayoutEffect(() => {
    if (!live) return
    for (const n of [-1, 1]) part(n)?.style.setProperty('left', `${n * stride()}px`)
    const mid = part(0)
    if (mid) mid.style.left = mid.style.top = ''
    align()
  })

  // 送っている途中で画面を離れた時に、下の物をずらしたままにしない
  useLayoutEffect(() => rest, []) // eslint-disable-line react-hooks/exhaustive-deps

  function down(e: PointerEvent): void {
    moved.current = false
    if (e.pointerType === 'mouse' || !e.isPrimary || e.clientX < EDGE || e.clientX > innerWidth - EDGE) return
    drag.current = { id: e.pointerId, x: e.clientX, y: e.clientY, from: e.clientX, on: false, past: [] }
  }

  function move(e: PointerEvent): void {
    const g = drag.current
    if (!g || e.pointerId !== g.id) return
    const dx = e.clientX - g.x
    if (!g.on) {
      const dy = e.clientY - g.y
      if (Math.hypot(dx, dy) < LOCK) return
      if (Math.abs(dx) < Math.abs(dy) * 1.2) {
        drag.current = null
        return
      }
      g.on = moved.current = true
      g.x = e.clientX
      // 前の送りが収まる途中なら、そこで止めて続きから動かす
      const at = run.current.length && box.current ? new DOMMatrix(getComputedStyle(box.current).transform).m41 : 0
      for (const a of run.current) a.cancel()
      run.current = []
      g.x -= at
      box.current?.setPointerCapture(g.id)
      if (!live) flushSync(() => setLive(true))
      put(at)
      return
    }
    g.past.push([e.timeStamp, e.clientX])
    while (g.past.length > 2 && e.timeStamp - g.past[0][0] > 90) g.past.shift()
    const max = stride()
    put(Math.max(-max, Math.min(max, dx)))
  }

  function up(e: PointerEvent, cancelled = false): void {
    const g = drag.current
    drag.current = null
    if (!g?.on || e.pointerId !== g.id) return
    const [a, b] = [g.past[0], g.past[g.past.length - 1]]
    // 指を止めてから離した時は、勢いなし
    const speed = a && b && b[0] > a[0] && e.timeStamp - b[0] < 80 ? (b[1] - a[1]) / (b[0] - a[0]) : 0
    const dx = x.current
    const w = stride()
    const far = Math.abs(dx) > w * 0.33 && speed * dx >= -0.1 * Math.abs(dx)
    // 払った向きに送る。前の送りが収まる途中で続けて払っても、1回分として数える
    const quick = Math.abs(speed) > 0.35 && speed * (e.clientX - g.from) > 0
    const n = cancelled ? 0 : quick ? (speed < 0 ? 1 : -1) : far ? (dx < 0 ? 1 : -1) : 0
    const y0 = drop(dx)
    const gap = n ? (sides.current[n]?.gap ?? 0) : 0
    put(0)
    // 日付を先に確定する。隣だった画面が真ん中になるので、その分だけずらした所から滑らせる
    if (n) quietChange(() => onStep(n))
    const from = dx + n * w
    if (still() || !box.current || Math.abs(from) < 1) return finish()
    const left = Math.abs(from)
    const timing = { duration: Math.max(180, Math.min(380, left / Math.max(Math.abs(speed), 0.9))), easing: 'cubic-bezier(.2,.7,.2,1)' }
    run.current = [
      box.current.animate([{ transform: `translateX(${from}px)` }, { transform: 'translateX(0)' }], timing),
      ...below().map((el) => el.animate([{ transform: `translateY(${y0 - gap}px)` }, { transform: 'translateY(0)' }], timing)),
    ]
    const first = run.current[0]
    first.onfinish = () => {
      if (run.current[0] === first) finish()
    }
  }
  function finish(): void {
    run.current = []
    setLive(false)
  }

  return (
    <div
      ref={box}
      className="pager"
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={(e) => up(e)}
      onPointerCancel={(e) => up(e, true)}
      onClickCapture={(e) => {
        // なぞって離した時に、下のボタンやリンクを押したことにしない
        if (!moved.current) return
        moved.current = false
        e.preventDefault()
        e.stopPropagation()
      }}
    >
      {(live ? [-1, 0, 1] : [0]).map((n) => (
        <div key={pageKey(n)} data-page={n} className={n ? 'page side' : 'page'} aria-hidden={n ? true : undefined} {...(n ? { inert: '' } : {})}>
          {page(n)}
        </div>
      ))}
    </div>
  )
}
