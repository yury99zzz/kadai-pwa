// 画面が変わる時の動き（新しいデザイン）。1か所にまとめ、各画面は data-* を付けるだけにする。
//
// 決まり：
// 1. 前と次の画面で本当に同じ物（同じ課題・同じコマの教室・同じ授業）だけをつなぐ
// 2. 0.6秒以内に終わる。動いている途中でも次を押せる
// 3. 終わった時の場所と中身は、必ず普段の表示のまま（React の描いた要素は書き換えない）
// 4. 動かすのは位置・拡大（transform）と透明度（opacity）だけ。幅・高さ・切り抜きを動かすと、
//    1コマごとに描き直しになり、iPhone でカクつく
// 5. 「視差効果を減らす」の設定では、すぐ切り替える
//
// data-m="鍵"：同じ鍵の物どうしをつなぐ（空白で区切って複数。前のものほど優先）。
//   data-kind="room" は枠、"sq" は四角。付けなければ、その中の文字どうしを優先して結ぶ
// 文字は glyphs.ts が、画面全体の同じ文字どうしを結んで滑らせる
import { Component, useLayoutEffect, useRef, type RefObject } from 'react'
import { flushSync } from 'react-dom'
import type { Location } from 'react-router-dom'

import { stopFold } from './fold'
import { flyGlyphs, linkGlyphs, readGlyphs, stopGlyphs, type Run } from './glyphs'

const EASE = 'cubic-bezier(.2,.8,.2,1)'
// 物の移動。動き出しも終わりもゆるやかで、途中がはっきり見える曲線
const MOVE = 'cubic-bezier(.4,.1,.12,1)'
const ROWS = '.task, .cal-item, .menu-row, .course-latest, .file-row, .syllabus-item, .notice-row, .rel-row, .week-cell .class'

export type Nav = 'tab' | 'open' | 'close' | 'same'

/** 下のタブごとの画面。先頭がタブの最初の画面 */
export const TABS = [
  ['/', '/a'],
  ['/calendar', '/timetable'],
  ['/materials', '/syllabus'],
  ['/menu', '/settings', '/patch-notes', '/admin', '/notices'],
]

export function tabOf(path: string): number {
  return TABS.findIndex((m) => m.some((p) => path === p || (p !== '/' && path.startsWith(p + '/'))))
}

/** 画面の移り方。タブの切り替え・開く・戻る・同じ画面の中の切り替え */
export function navKind(from: string, to: string, type: string): Nav {
  if (from === to) return 'same'
  const root = (p: string) => TABS.some((t) => t[0] === p)
  if (root(to)) return !root(from) && (type === 'POP' || tabOf(from) === tabOf(to)) ? 'close' : 'tab'
  if (type === 'REPLACE') return 'same'
  return type === 'POP' && !root(from) ? 'close' : 'open'
}

type Box = { left: number; top: number; width: number; height: number }
type Spot = { el: Element; box: Box; kind: string; label: string; warn: boolean }
type Words = { text: string; boxes: Box[]; size: number }
type Snap = {
  kind: Nav
  path: string
  spots: Map<string, Spot>
  cover?: string
  hit: Box | null
  glyphs: Run[]
  clone: HTMLElement | null
  /** 資料から戻る時に見ていたページ（場所と、絵の写し） */
  paper: { box: Box; art: HTMLCanvasElement | null } | null
}

const still = () => typeof matchMedia !== 'function' || matchMedia('(prefers-reduced-motion: reduce)').matches || !Element.prototype.animate
const seen = (b: Box) => b.top + b.height > -40 && b.top < innerHeight + 40
const all = (q: string) => [...document.querySelectorAll<HTMLElement>(q)]
const app = () => document.querySelector<HTMLElement>('.app')

// 押した行。詳細は、この行の枠が広がって開く
let pressed: { row: HTMLElement; at: number } | null = null
// iPhone の画面の端から戻る操作は、端末の側で動きが付くので、重ねない
let nativeMove = false
if (typeof document !== 'undefined') {
  document.addEventListener(
    'click',
    (e) => {
      const el = (e.target as Element).closest?.<HTMLElement>('a,button')
      pressed = el ? { row: el.closest<HTMLElement>(ROWS) ?? el, at: performance.now() } : null
    },
    true,
  )
  window.addEventListener('popstate', (e) => {
    nativeMove = !!(e as PopStateEvent & { hasUAVisualTransition?: boolean }).hasUAVisualTransition
    pressed = null
  })
}

function wordsOf(el: Element | null | undefined): Words | null {
  if (!el) return null
  const boxes: Box[] = []
  let text = ''
  const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
  const range = document.createRange()
  for (let n = walk.nextNode(); n && text.length < 90; n = walk.nextNode()) {
    const s = n.nodeValue ?? ''
    for (let i = 0; i < s.length && text.length < 90; i++) {
      range.setStart(n, i)
      range.setEnd(n, i + 1)
      text += s[i]
      boxes.push(range.getBoundingClientRect())
    }
  }
  return { text, boxes, size: parseFloat(getComputedStyle(el).fontSize) }
}

function takeSpots(): Map<string, Spot> {
  const out = new Map<string, Spot>()
  for (const el of all('.app [data-m]')) {
    const box = el.getBoundingClientRect()
    if (!box.width || el.closest('[inert]') || !seen(box)) continue
    const spot = { el, box, kind: el.dataset.kind ?? 'text', label: el.dataset.label || (el.textContent ?? ''), warn: el.classList.contains('changed') }
    for (const k of el.dataset.m!.split(' ')) if (k && !out.has(k)) out.set(k, spot)
  }
  return out
}

/** 画面に見えている分だけの写し。見えない所は同じ高さの空きにして軽くする */
function copyOf(root: HTMLElement, cls: string): HTMLElement {
  const b = root.getBoundingClientRect()
  const copy = (el: HTMLElement, depth: number): HTMLElement => {
    const c = el.cloneNode(depth === 0) as HTMLElement
    if (depth === 0) return c
    for (const k of el.childNodes) {
      if (!(k instanceof HTMLElement)) {
        c.append(k.cloneNode(true))
        continue
      }
      const r = k.getBoundingClientRect()
      if (r.height > 0 && !seen(r)) {
        const gap = document.createElement(k.tagName === 'LI' ? 'li' : 'div')
        gap.style.cssText = `height:${r.height}px;margin:${getComputedStyle(k).margin};list-style:none`
        c.append(gap)
      } else c.append(copy(k, k.childElementCount > 3 ? depth - 1 : 0))
    }
    return c
  }
  const c = copy(root, 3)
  for (const e of [c, ...c.querySelectorAll('[id],[data-m],[data-row]')]) for (const a of ['id', 'data-m', 'data-row']) e.removeAttribute(a)
  c.classList.add('copy')
  c.style.cssText = `position:absolute;left:${b.left}px;top:${b.top}px;width:${b.width}px;margin:0`
  const layer = document.createElement('div')
  layer.className = `fly layer ${cls}`
  layer.setAttribute('aria-hidden', 'true')
  layer.inert = true
  layer.append(c)
  // 横に送ってあった日付の帯は、写しでも同じ所を見せる（画面に入れた後でないと効かない）
  return layer
}

function take(kind: Nav, path: string): Snap | null {
  stopFold()
  settle()
  if (still() || nativeMove || document.visibilityState !== 'visible') return null
  const s: Snap = { kind, path, spots: new Map(), hit: null, glyphs: [], clone: null, paper: null }
  if (kind === 'tab' || kind === 'same') {
    s.spots = takeSpots()
    s.glyphs = readGlyphs(all('.app'))
    return s
  }
  const root = app()
  if (!root) return null
  if (kind === 'open') {
    if (!pressed || performance.now() - pressed.at > 4000 || !pressed.row.isConnected) return null
    s.hit = pressed.row.getBoundingClientRect()
    s.cover = pressed.row.querySelector<HTMLImageElement>('.textbook-cover')?.currentSrc
  } else s.paper = takePaper(root)
  s.glyphs = readGlyphs([root])
  // 前の画面の写し。退く間だけ見せて、すぐ捨てる
  s.clone = copyOf(root, kind)
  // 文字は glyphs.ts が動かすので、写しのほうは枠や線だけにする
  s.clone.classList.add('glyphs-on')
  return s
}

/** 資料の画面で、いま一番上に見えているページ */
function takePaper(root: HTMLElement): Snap['paper'] {
  const top = root.querySelector('header.top')?.getBoundingClientRect().bottom ?? 0
  const page = [...root.querySelectorAll<HTMLElement>('[data-pdf-page]')].find((p) => p.getBoundingClientRect().bottom > top + 8)
  if (!page) return null
  const { left, top: y, width, height } = page.getBoundingClientRect()
  const from = page.querySelector('canvas')
  let art: HTMLCanvasElement | null = null
  if (from?.width) {
    art = document.createElement('canvas')
    art.width = Math.round(width * 1.5)
    art.height = Math.round(height * 1.5)
    art.getContext('2d')?.drawImage(from, 0, 0, art.width, art.height)
  }
  return { box: { left, top: y, width, height }, art }
}

type Frames = Keyframe[]
/** タブの切り替え（下のメニュー・日週月・未提出と提出済み）。1日に何度も押すので短くする */
const TAB = 350
const OPEN = 680
const CLOSE = 560
const px = (n: number) => `${n.toFixed(2)}px`

function fly(cls: string, kids?: string): HTMLElement {
  const g = document.createElement('div')
  g.className = `fly ${cls}`
  g.setAttribute('aria-hidden', 'true')
  if (kids) g.textContent = kids
  document.body.append(g)
  return g
}
const gone = (a: Animation, e: Element) => a.finished.then(() => e.remove(), () => e.remove())

// 動かしている間に画面を指で送り始めたら、すぐ普段の表示に戻す
const hidden = new Set<Animation>()
function settle(): void {
  stopGlyphs()
  for (const e of all('.fly')) e.remove()
  document.documentElement.classList.remove('leaf-on')
  for (const a of hidden) a.cancel()
  hidden.clear()
}
if (typeof document !== 'undefined') {
  document.addEventListener('touchmove', settle, { passive: true })
  document.addEventListener('wheel', settle, { passive: true })
}
/** 写しが飛んでいる間、本物を隠しておく。着く直前に下へ出しておき、写しのほうを薄くして消す */
function hide(el: Element, duration: number): void {
  const a = el.animate([{ opacity: 0 }, { opacity: 0, offset: 0.74 }, { opacity: 1, offset: 0.74 }, { opacity: 1 }], { duration })
  hidden.add(a)
  const end = () => hidden.delete(a)
  a.finished.then(end, end)
}

/** 物を a の場所と大きさから b へ動かす（位置と拡大だけ） */
function block(cls: string, a: Box, b: Box, o: KeyframeAnimationOptions): HTMLElement {
  // 大きいほうの大きさで作って縮める（引き伸ばすと枠の線が太くなる）
  const w = Math.max(a.width, b.width)
  const h = Math.max(a.height, b.height)
  const at = (r: Box) => ({ transform: `translate(${px(r.left)},${px(r.top)}) scale(${r.width / w},${r.height / h})` })
  const g = fly(cls)
  g.style.width = px(w)
  g.style.height = px(h)
  gone(g.animate([at(a), at(b)], { fill: 'both', easing: MOVE, ...o }), g)
  g.animate([{ opacity: 1 }, { opacity: 1, offset: 0.76 }, { opacity: 0 }], { fill: 'both', ...o })
  return g
}

/** 同じ鍵の物をつなぐ。本物は隠し、写しを上に重ねて飛ばす */
function connect(s: Snap, done: Set<string>): void {
  const next = new Map<string, HTMLElement>()
  for (const el of all('.app [data-m]')) {
    for (const k of el.dataset.m!.split(' ')) if (k && !next.has(k) && s.spots.get(k)?.el !== el) next.set(k, el)
  }
  // 先に全部測ってから、まとめて動かす（測ると書くを交互にすると遅い）
  const jobs: { k: string; el: HTMLElement; old: Spot; box: Box; css: CSSStyleDeclaration }[] = []
  const used = new Set<Element>()
  for (const [k, old] of s.spots) {
    const el = next.get(k)
    // 枠は枠と、四角は四角とだけつなぐ（ちがう物に化けさせない）
    if (done.has(k) || !el || old.kind === 'text' || el.dataset.kind !== old.kind || used.has(el) || used.has(old.el)) continue
    const box = el.getBoundingClientRect()
    if (!box.width || (!seen(box) && !seen(old.box))) continue
    done.add(k)
    used.add(el).add(old.el)
    jobs.push({ k, el, old, box, css: getComputedStyle(el) })
  }
  jobs.forEach(({ el, old, box, css }) => {
    const o = { duration: TAB }
    hide(el, TAB)
    if (old.kind === 'room') {
      const g = block('plate', old.box, box, o)
      g.style.border = css.border
      g.style.background = css.backgroundColor
      return
    }
    const g = block('dot', old.box, box, o)
    g.style.background = css.backgroundColor
    g.style.border = css.border
  })
}

/** 資料の紙。行の右端にある小さな紙が、ページの場所まで立ち上がる（戻る時は逆） */
function paper(row: Box, page: Box, opening: boolean, art: HTMLCanvasElement | null = null, late = 0): void {
  const k = Math.min((row.height * 0.8) / page.height, 0.4)
  const small = `translate(${px(row.left + row.width - page.width * k)},${px(row.top + (row.height - page.height * k) / 2)}) scale(${k})`
  const big = `translate(${px(page.left)},${px(page.top)}) scale(1)`
  const g = fly('leaf')
  g.style.width = px(page.width)
  g.style.height = px(page.height)
  if (art) g.append(art)
  const duration = opening ? OPEN : CLOSE
  // 地は黒で文字が白い。白い紙の上を通る間に読めなくならないよう、紙に地の色をかぶせておく
  const shade = document.createElement('i')
  g.append(shade)
  shade.animate(
    opening ? [{ opacity: 0.82 }, { opacity: 0.82, offset: 0.7 }, { opacity: 0 }] : [{ opacity: 0 }, { opacity: 0.82, offset: 0.2 }, { opacity: 0.82 }],
    { duration, fill: 'both' },
  ).currentTime = late
  const go = g.animate([{ transform: opening ? small : big }, { transform: opening ? big : small }], { duration, easing: MOVE, fill: 'both' })
  if (opening) {
    // 着くまで本物の1ページ目は隠し、着いたら紙を薄くして入れ替わる
    document.documentElement.classList.add('leaf-on')
    const land = () => {
      if (!g.isConnected) return
      document.documentElement.classList.remove('leaf-on')
      gone(g.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 160, fill: 'both' }), g)
    }
    go.finished.then(land, land)
  } else gone(go, g)
  const show = g.animate(
    opening
      ? [{ opacity: 0 }, { opacity: 1, offset: 0.12 }, { opacity: 1 }]
      : [{ opacity: 1 }, { opacity: 1, offset: 0.62 }, { opacity: 0, offset: 0.92 }, { opacity: 0 }],
    { duration, fill: 'both' },
  )
  go.currentTime = show.currentTime = late
}

/** 開く・戻る。押した行の大きさの板が画面いっぱいに広がり、その上に中身が出る（戻る時は逆） */
function depth(s: Snap): (() => void) | null {
  const root = app()
  if (!root) return null
  const full: Box = { left: -1, top: -1, width: innerWidth + 2, height: innerHeight + 2 }
  const plate = (a: Box, b: Box, frames: Frames | null, duration: number) => {
    const g = fly('panel')
    g.style.width = px(full.width)
    g.style.height = px(full.height)
    const at = (r: Box) => `translate(${px(r.left)},${px(r.top)}) scale(${r.width / full.width},${r.height / full.height})`
    gone(g.animate([{ transform: at(a) }, { transform: at(b) }], { duration, easing: MOVE, fill: 'both' }), g)
    if (frames) g.animate(frames, { duration, fill: 'both' })
    // 板の上と下の線。板と一緒に拡大すると太さが変わるので、別に動かす
    for (const side of [0, 1]) {
      const l = fly('edge')
      l.style.width = px(full.width)
      const to = (r: Box) => `translate(${px(r.left)},${px(r.top + side * (r.height - 1))}) scaleX(${r.width / full.width})`
      gone(l.animate([{ transform: to(a) }, { transform: to(b) }], { duration, easing: MOVE, fill: 'both' }), l)
      l.animate([{ opacity: 1 }, { opacity: 1, offset: 0.6 }, { opacity: 0 }], { duration, fill: 'both' })
    }
  }
  if (s.kind === 'open') {
    if (!s.hit) return null
    // 前の画面の文字が、開いた画面の同じ文字の場所へ飛ぶ。残りは押した行から広がる
    if (s.cover) {
      const cover = fly('book')
      const image = document.createElement('img')
      image.src = s.cover
      cover.append(image)
      gone(cover.animate([
        { transform: 'perspective(1100px) rotateY(0deg)' },
        { transform: 'perspective(1100px) rotateY(-105deg)' },
      ], { duration: 520, easing: 'ease-in-out', fill: 'both' }), cover)
      return null
    }
    const more = flyGlyphs(s.glyphs, () => all('.app:not(.copy)'), OPEN, { row: s.hit, opening: true })
    if (s.clone) {
      const c = s.clone
      document.body.append(c)
      c.style.transformOrigin = `50% ${px(s.hit.top + s.hit.height / 2)}`
      gone(c.animate([{ transform: 'scale(1)', opacity: 1 }, { opacity: 0, offset: 0.5 }, { transform: 'scale(1.18)', opacity: 0 }], { duration: OPEN, easing: MOVE, fill: 'both' }), c)
    }
    plate(s.hit, full, null, OPEN)
    // 資料の画面は少し遅れて届くことがある。届いた時に、過ぎた分だけ進めた所から紙を出す
    const row = s.hit
    const began = performance.now()
    let flown = false
    const lift = () => {
      const late = performance.now() - began
      const page = flown || late > OPEN * 0.6 ? null : app()?.querySelector('[data-paper],[data-pdf-page="1"]')?.getBoundingClientRect()
      if (!page?.width) return
      flown = true
      paper(row, page, true, null, late)
    }
    lift()
    root.animate([{ opacity: 0 }, { opacity: 0, offset: 0.34 }, { opacity: 1, offset: 0.8 }, { opacity: 1 }], { duration: OPEN })
    return () => {
      more?.()
      lift()
    }
  }
  // 戻る：開いた時の行へ縮む。行が見つからなければ、うすくなって消えるだけ
  const link = all('.app a[href]').find((a) => decodeURIComponent(a.getAttribute('href')!) === decodeURIComponent(s.path))
  const row = link?.closest<HTMLElement>(ROWS) ?? link
  const to = row?.getBoundingClientRect()
  const found = !!to && !!to.width && seen(to)
  if (found) flyGlyphs(s.glyphs, () => all('.app:not(.copy)'), CLOSE, { row: to, opening: false })
  else s.clone?.classList.remove('glyphs-on')
  root.style.transformOrigin = found ? `50% ${px(to.top + to.height / 2 - root.getBoundingClientRect().top)}` : ''
  if (found) {
    if (s.paper) paper(to, s.paper.box, false, s.paper.art)
    plate(full, to, [{ opacity: 1 }, { opacity: 1, offset: 0.6 }, { opacity: 0 }], CLOSE)
    const a = root.animate([{ transform: 'scale(1.05)' }, { transform: 'scale(1)' }], { duration: CLOSE, easing: MOVE })
    const end = () => void (root.style.transformOrigin = '')
    a.finished.then(end, end)
  }
  if (s.clone) {
    const c = s.clone
    document.body.append(c)
    gone(c.animate([{ opacity: 1 }, { opacity: 0 }], { duration: found ? 200 : 260, easing: 'ease-out', fill: 'both' }), c)
  }
  return null
}

/** 選んでいる所を示す印を1つだけ置き、伸ばして次の場所へ移す（下のタブ・切り替えの下線） */
export function useMark(mark: RefObject<HTMLElement>, on: string, dep: string): void {
  const was = useRef<[number, number] | null>(null)
  useLayoutEffect(() => {
    const m = mark.current
    const a = m?.parentElement?.querySelector<HTMLElement>(on)
    if (!m || !a) return
    const x = a.offsetLeft
    const w = a.offsetWidth
    const p = was.current
    was.current = [x, w]
    m.style.transform = `translateX(${x}px)`
    m.style.width = `${w}px`
    if (!p || p[0] === x || still()) return
    const at = (l: number, width: number) => `translateX(${px(l)}) scaleX(${width / w})`
    // 途中で少しだけ伸びる
    const wide = Math.max(p[1], w) * 1.22
    const mid = (p[0] + p[1] / 2 + x + w / 2) / 2
    m.animate(
      [
        { transform: at(...p), easing: 'cubic-bezier(.45,0,.75,.6)' },
        { transform: at(mid - wide / 2, wide), offset: 0.36, easing: 'cubic-bezier(.2,.5,.2,1)' },
        { transform: at(x, w) },
      ],
      { duration: TAB },
    )
  }, [mark, on, dep])
  // 画面を回した時など、並びの幅が変わったら置き直す
  useLayoutEffect(() => {
    const m = mark.current
    const row = m?.parentElement
    if (!m || !row || typeof ResizeObserver !== 'function') return
    const ro = new ResizeObserver(() => {
      const a = row.querySelector<HTMLElement>(on)
      if (!a || (was.current?.[0] === a.offsetLeft && was.current[1] === a.offsetWidth)) return
      was.current = [a.offsetLeft, a.offsetWidth]
      m.style.transform = `translateX(${a.offsetLeft}px)`
      m.style.width = `${a.offsetWidth}px`
    })
    ro.observe(row)
    return () => ro.disconnect()
  }, [mark, on, dep])
}

/**
 * いま作った動きを止めておき、最初の1コマが画面に出てから一斉に始める。
 * 開いた直後は最初の1コマを描くのに時間がかかる。待たずに始めると、その間に動きが進み、前半が飛んで速く見える
 */
function together(): void {
  const list = document.getAnimations().filter((a) => a.playState === 'running' && Number(a.currentTime ?? 0) < 20)
  for (const a of list) a.pause()
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      // 途中でやめた動き（idle）は、始めない
      for (const a of list) if (a.playState === 'paused') a.play()
    }),
  )
}

let watch: MutationObserver | null = null
let timer = 0

function play(s: Snap | null): void {
  watch?.disconnect()
  if (!s) return
  const done = new Set<string>()
  let more: (() => void) | null
  if (s.kind === 'open' || s.kind === 'close') more = depth(s)
  else {
    // 先に文字を読む（枠を隠すのはその後）
    more = flyGlyphs(s.glyphs, () => all('.app:not(.copy)'), TAB)
    connect(s, done)
  }
  together()
  // 中身が少し遅れて届く画面では、届いた分をその場でつなぐ（遅すぎる分はつながない）
  const root = app()
  if (!root || !more) return
  const next = more
  watch = new MutationObserver(() => {
    next()
    if (s.kind === 'tab' || s.kind === 'same') connect(s, done)
  })
  watch.observe(root, { childList: true, characterData: true, subtree: true })
  window.setTimeout((w: MutationObserver) => w.disconnect(), 700, watch)
}

/** 開いた直後の空き時間に、切り替えの計算を一度しておく（初めての計算は遅い）。画面は変えない */
export function warmUp(): void {
  if (still() || document.querySelector('.fly,.glyphs')) return
  const read = () => readGlyphs(all('.app'))
  linkGlyphs(read(), read())
  takeSpots()
}

/** 履歴の1つごとの、離れた時のスクロールの位置 */
const places = new Map<string, number>()

/** URL が変わる直前の画面を覚え、変わった直後につなぐ。.app より前に置く */
export class Bridge extends Component<{ location: Location; type: string }> {
  getSnapshotBeforeUpdate(prev: Readonly<{ location: Location }>): Snap | null {
    const a = prev.location
    const b = this.props.location
    if (a.pathname === b.pathname && a.search === b.search) return null
    if (this.props.type !== 'POP') places.set(a.key, scrollY)
    const kind = navKind(a.pathname, b.pathname, this.props.type)
    const s = take(kind, a.pathname + a.search)
    nativeMove = false
    const html = document.documentElement
    html.dataset.nav = s ? kind : ''
    window.clearTimeout(timer)
    timer = window.setTimeout(() => delete html.dataset.nav, 1000)
    return s
  }
  componentDidUpdate(prev: Readonly<{ location: Location }>, _: unknown, s: Snap | null) {
    // 別の画面は上から始める（課題の一覧と資料は、各画面が前の位置に戻す）
    // 戻った時は、離れた時の位置へ。端末に任せると、画面を描く前に位置が決まって上に飛ぶことがある
    const { key, pathname } = this.props.location
    if (prev.location.pathname !== pathname) window.scrollTo(0, (this.props.type === 'POP' && places.get(key)) || 0)
    // 各画面がスクロール位置を戻し終えてから、描く前に測る
    if (s) queueMicrotask(() => play(s))
  }
  render() {
    return null
  }
}

/** 一覧を横へ送って入れ替える（課題のタブ）。前の一覧が出ていくのと同時に、次の一覧が入る */
export function slideList(dir: 1 | -1, change: () => void): void {
  settle()
  const old = still() ? null : document.querySelector<HTMLElement>('.home-list')
  const layer = old && copyOf(old, 'slide')
  const head = layer ? readGlyphs(all('.app header.top h1')) : []
  flushSync(change)
  const now = document.querySelector<HTMLElement>('.home-list')
  if (!layer || !now) return
  flyGlyphs(head, () => all('.app header.top h1'), TAB)
  const w = Math.min(innerWidth, 640)
  document.body.append(layer)
  gone(layer.animate([{ transform: 'translateX(0)', opacity: 1 }, { transform: `translateX(${-dir * w}px)`, opacity: 0 }], { duration: TAB, easing: MOVE, fill: 'both' }), layer)
  now.animate([{ transform: `translateX(${dir * w}px)` }, { transform: 'translateX(0)' }], { duration: TAB, easing: MOVE })
  together()
}

/** 指で送って日付を変える時。画面は指と一緒に動いているので、見出しの文字だけを次の文へ滑らせる */
export function quietChange(change: () => void): void {
  settle()
  const heads = () => all('.app header.top h1, .cal-nav b')
  const words = still() ? [] : readGlyphs(heads())
  nativeMove = true
  flushSync(change)
  nativeMove = false
  if (words.length) flyGlyphs(words, heads, 420)
}

const PARTS = '.home-list .task, .home-list .day-head, .home-list details'
/** 一覧から行が減った時に、下の行を滑らせて詰める */
export function closeUp(change: () => void): void {
  if (still()) return change()
  const was = new Map(all(PARTS).map((e) => [e, e.getBoundingClientRect().top]))
  flushSync(change)
  const jobs = all(PARTS).flatMap((e) => {
    const from = was.get(e)
    const b = e.getBoundingClientRect()
    return from === undefined || (!seen(b) && from > innerHeight) || Math.abs(from - b.top) < 1 ? [] : [{ e, dy: from - b.top }]
  })
  for (const { e, dy } of jobs) e.animate([{ transform: `translateY(${px(dy)})` }, { transform: 'translateY(0)' }], { duration: 440, easing: MOVE })
}

/** 提出済みにした時：四角が塗られ、題名に線が引かれ、四角がタブへ飛び、行が消える。戻り値は取り消し */
export async function submitMotion(row: HTMLElement | null, to: HTMLElement | null): Promise<() => void> {
  const sq = row?.querySelector<HTMLElement>('.task-check > span')
  if (!row || !sq || still()) return () => undefined
  settle()
  const from = sq.getBoundingClientRect()
  const end = to?.getBoundingClientRect()
  const words = wordsOf(row.querySelector('[data-title]'))
  const lines = new Map<number, [number, number, number]>()
  for (const b of words?.boxes ?? []) {
    const y = Math.round(b.top + b.height / 2)
    const o = lines.get(y)
    lines.set(y, [Math.min(o?.[0] ?? b.left, b.left), Math.max(o?.[1] ?? 0, b.left + b.width), y])
  }
  const g = fly('ghost')
  g.style.width = px(from.width)
  g.style.height = px(from.height)
  const at = (b: Box, k: number) =>
    `translate(${px(b.left + b.width / 2 - from.width / 2)},${px(b.top + b.height / 2 - from.height / 2)}) scale(${k})`
  g.animate([{ transform: at(from, 0) }, { transform: at(from, 1) }], { duration: 240, easing: EASE, fill: 'both' })
  let i = 0
  for (const [l, r, y] of lines.values()) {
    const s = fly('strike')
    s.style.cssText = `left:${px(l)};top:${px(y)};width:${px(r - l)}`
    s.animate([{ transform: 'scaleX(0)' }, { transform: 'scaleX(1)' }], { duration: 260, delay: 60 + i++ * 80, easing: EASE, fill: 'both' })
    window.setTimeout(() => s.remove(), 420 + lines.size * 60)
  }
  await new Promise((r) => window.setTimeout(r, 300 + lines.size * 60))
  if (end) gone(g.animate([{ transform: at(from, 1) }, { transform: at(end, 0.4) }], { duration: 520, easing: MOVE, fill: 'both' }), g)
  else g.remove()
  if (!row.isConnected) return () => undefined
  const out = row.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 160, easing: 'ease-out', fill: 'forwards' })
  await out.finished.catch(() => undefined)
  return () => out.cancel()
}
