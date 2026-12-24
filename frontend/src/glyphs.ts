// 前の画面の文字を、次の画面の同じ文字の場所まで滑らせる。
//
// 1. 前の画面で見えている文字の場所を1文字ずつ覚える
// 2. 次の画面の文字と突き合わせる。長く一致する言葉から先に結び、残りは1文字ずつ近いものと結ぶ
// 3. 結べた文字は飛び、結べない文字はその場で消える・現れる
// 飛ぶ文字は最初から「次の画面の見た目」なので、終わった時に写しを外しても何も変わらない

import { hold, release } from './calm'

type Look = Record<string, string>
export type Glyph = { c: string; x: number; y: number; w: number; h: number; used?: boolean }
export type Run = { gs: Glyph[]; keys: string[]; look: Look; size: number }
export type Link = { to: Run; i: number; from: Run; j: number; n: number }

const COPY = ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'fontVariantNumeric', 'fontFeatureSettings', 'letterSpacing', 'color', 'textDecorationLine', 'textUnderlineOffset']
const MOVE = 'cubic-bezier(.4,.1,.12,1)'
const MAX = 150
const px = (n: number) => `${n.toFixed(2)}px`

/** 見えている文字を、1行ずつのまとまりで読み取る */
/** 閉じている折りたたみの中か（見えないのに、位置と大きさは返ってくる） */
export function folded(el: Element): boolean {
  for (let d = el.closest('details:not([open])'); d; d = d.parentElement?.closest('details:not([open])') ?? null)
    if (!d.querySelector(':scope > summary')?.contains(el)) return true
  return false
}

export function readGlyphs(roots: Iterable<Element>): Run[] {
  const out: Run[] = []
  const range = document.createRange()
  for (const root of roots) {
    // 開いた折りたたみの中身がせり上がる途中だと、位置がずれて読めるので先に終わらせる
    for (const a of root.getAnimations?.({ subtree: true }) ?? []) if ((a as CSSAnimation).animationName === 'rise') a.finish()
    const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
    const looks = new Map<Element, { look: Look; size: number; keys: string[]; right: number; dots: boolean } | null>()
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const s = n.nodeValue ?? ''
      const el = n.parentElement
      if (!el || !s.trim()) continue
      range.selectNodeContents(n)
      const all = range.getBoundingClientRect()
      if (!all.width || all.bottom < 0 || all.top > innerHeight) continue
      if (!looks.has(el)) {
        const css = getComputedStyle(el)
        // 1行に収まらず「…」で切れている所（枠は、その文字の親か、もう1つ上）
        const box = [el, el.parentElement].find((e) => e && getComputedStyle(e).textOverflow === 'ellipsis' && e.scrollWidth > e.clientWidth)
        const skip = el.closest('.sr-only,svg,select,textarea,[inert]') || folded(el)
        looks.set(
          el,
          skip
            ? null
            : {
                // 塗った四角（今日・次の締切・次の教室）の文字は、地の色も一緒に運ぶ。黒い文字だけが黒い画面を飛ぶと見えない
                look: Object.fromEntries([...COPY, ...(css.borderRadius === '0px' ? ['backgroundColor'] : [])].map((k) => [k, css[k as 'color']])),
                size: parseFloat(css.fontSize),
                keys: (el.closest<HTMLElement>('[data-m]')?.dataset.m ?? '').split(' ').filter(Boolean),
                right: box ? box.getBoundingClientRect().right - parseFloat(css.fontSize) : css.overflowX === 'visible' ? Infinity : el.getBoundingClientRect().right,
                dots: !!box,
              },
        )
      }
      const info = looks.get(el)
      if (!info) continue
      let run: Run | null = null
      for (let i = 0; i < s.length; ) {
        const c = String.fromCodePoint(s.codePointAt(i)!)
        range.setStart(n, i)
        range.setEnd(n, i + c.length)
        i += c.length
        const b = range.getBoundingClientRect()
        if (info.dots && run && b.right > info.right + 1) {
          const p: Glyph = (run as Run).gs[(run as Run).gs.length - 1]
          ;(run as Run).gs.push({ c: '…', x: p.x + p.w, y: p.y, w: info.size, h: p.h })
          break
        }
        if (!b.width || b.right > info.right + 1 || b.bottom < 0 || b.top > innerHeight || b.right < 0 || b.left > innerWidth) {
          run = null
          continue
        }
        const last: Glyph | undefined = run?.gs[run.gs.length - 1]
        if (!run || !last || Math.abs(last.y - b.top) > 2) out.push((run = { gs: [], keys: info.keys, look: info.look, size: info.size }))
        run.gs.push({ c: c.trim() ? c : ' ', x: b.left, y: b.top, w: b.width, h: b.height })
      }
    }
  }
  return out
}

/** 1文字だけの時に、どこまで遠くと結ぶか。数字や句読点はどこにでもあるので、近くだけ */
function reach(c: string): number {
  if (/[\p{Script=Han}]/u.test(c)) return 460
  if (/[\p{Script=Hiragana}\p{Script=Katakana}]/u.test(c)) return 280
  return 130
}

/** 同じ文字どうしを結ぶ。同じ物（keys）の中を先に、長い一致を先に、近いものを先に */
export function linkGlyphs(from: Run[], to: Run[], wide = 1): Link[] {
  const links: Link[] = []
  const free = (r: Run, i: number, n: number) => {
    for (let k = i; k < i + n; k++) if (r.gs[k].used) return false
    return true
  }
  const text = (r: Run, i: number, n: number) => {
    let s = ''
    for (let k = i; k < i + n; k++) s += r.gs[k].c
    return s
  }
  for (const same of [true, false]) {
    for (let n = 16; n >= 1; n--) {
      const at = new Map<string, [Run, number][]>()
      for (const r of from) {
        if (same && !r.keys.length) continue
        for (let i = 0; i + n <= r.gs.length; i++) {
          if (!free(r, i, n)) continue
          const s = text(r, i, n)
          if (s[0] === ' ' || s[s.length - 1] === ' ') continue
          const l = at.get(s)
          if (l) l.push([r, i])
          else at.set(s, [[r, i]])
        }
      }
      if (!at.size) continue
      for (const r of to) {
        if (same && !r.keys.length) continue
        for (let i = 0; i + n <= r.gs.length; i++) {
          if (!free(r, i, n)) continue
          const g = r.gs[i]
          let best: [Run, number] | null = null
          let near = n === 1 && !same ? reach(g.c) * wide : n === 2 && !same && /^[\d:/.]+$/.test(text(r, i, n)) ? 200 * wide : Infinity
          for (const c of at.get(text(r, i, n)) ?? []) {
            if (!free(c[0], c[1], n) || (same && !c[0].keys.some((k) => r.keys.includes(k)))) continue
            const o = c[0].gs[c[1]]
            const d = Math.hypot(o.x - g.x, o.y - g.y)
            if (d < near) {
              near = d
              best = c
            }
          }
          if (!best) continue
          for (let k = 0; k < n; k++) best[0].gs[best[1] + k].used = r.gs[i + k].used = true
          links.push({ to: r, i, from: best[0], j: best[1], n })
        }
      }
    }
  }
  return links
}

/** 結べなかった文字を、続いている分ごとに返す */
function rest(runs: Run[]): [Run, number, number][] {
  const out: [Run, number, number][] = []
  for (const r of runs) {
    for (let i = 0; i < r.gs.length; i++) {
      if (r.gs[i].used) continue
      const s = i
      while (i + 1 < r.gs.length && !r.gs[i + 1].used) i++
      out.push([r, s, i - s + 1])
    }
  }
  return out
}

function piece(r: Run, i: number, n: number): HTMLElement {
  const g = r.gs[i]
  const e = document.createElement('span')
  e.textContent = r.gs.slice(i, i + n).map((x) => x.c).join('')
  Object.assign(e.style, r.look, { left: px(g.x), top: px(g.y), lineHeight: px(g.h) })
  return e
}
function group(cls: string): HTMLElement {
  const g = document.createElement('div')
  g.className = `glyphs ${cls}`
  g.setAttribute('aria-hidden', 'true')
  return g
}

let stop: (() => void) | null = null
/** 動きをやめて、普段の表示に戻す */
export const stopGlyphs = () => stop?.()

/** 開く・戻る時。結べない文字も、押した行（row）の中から広がって出る（戻る時は行へ集まって消える） */
export type Depth = { row: { left: number; top: number; width: number; height: number }; opening: boolean }

/** 画面全体を row の中に縮めた時の、その文字の場所からの動き */
function inRow(g: Glyph, row: Depth['row']): string {
  const x = row.left + (g.x / innerWidth) * row.width * 0.9 - g.x
  const y = row.top + (Math.min(Math.max(g.y, 0), innerHeight) / innerHeight) * Math.max(row.height - g.h, 8) - g.y
  return `translate(${px(x)},${px(y)}) scale(.62)`
}

/**
 * from の文字を、roots() の文字へ滑らせる。
 * 戻り値は、中身が遅れて届いた時に呼ぶもの（そこまで進んだ所から、届いた文字も入れて続ける）
 */
export function flyGlyphs(from: Run[], roots: () => Element[], duration: number, depth?: Depth): () => void {
  stopGlyphs()
  hold(duration + 600)
  let layers: HTMLElement[] = []
  let covered: Element[] = []
  let moving = 0
  // 進み具合は、時計ではなく動きそのものから読む。準備に時間がかかっても、その分を飛ばさない
  let lead: Animation | null = null
  let leave: Animation | null = null
  const at = (a: Animation | null) => Number(a?.currentTime ?? 0)
  // 途中から作り直した分は、今まで見えていた所から続ける
  const from0 = (a: Animation, t: number) => {
    if (t > 0) a.currentTime = t
    return a
  }
  const clear = () => {
    if (lead) lead.onfinish = null
    for (const e of layers) e.remove()
    for (const e of covered) e.classList.remove('glyphs-on')
    layers = []
    covered = []
  }
  const end = () => {
    clear()
    if (stop === end) stop = null
    release()
  }
  const run = () => {
    let passed = at(lead)
    // 終わりぎわに届いた分は、着いた時にそのまま現れる
    if (passed > duration * 0.75) return
    // 前の画面の文字は、作り直しても、もう一度出さない
    const faded = at(leave)
    const targets = roots()
    const to = readGlyphs(targets)
    for (const r of from) for (const g of r.gs) g.used = false
    const links = linkGlyphs(from, to, depth ? 2.4 : 1)
    // まだ「読み込み中」くらいしか出ていなかったなら、届いた所から始める。
    // 開く・戻るでは、題名がもう飛んでいるので、始めからやり直さない（戻って飛び直して見える）
    if (moving === 0 || (!depth && moving < 20)) passed = 0
    // 多すぎる時は、長い言葉と大きい文字を優先し、残りはその場で現れるだけにする
    const moved = links.filter((l) => {
      const a = l.from.gs[l.j]
      const b = l.to.gs[l.i]
      return Math.hypot(a.x - b.x, a.y - b.y) > 0.6 || l.from.size !== l.to.size
    })
    moved.sort((a, b) => b.n * b.to.size - a.n * a.to.size)
    for (const l of moved.slice(MAX)) for (let k = 0; k < l.n; k++) l.from.gs[l.j + k].used = l.to.gs[l.i + k].used = false
    const flying = moved.slice(0, MAX)
    moving = flying.reduce((n, l) => n + l.n, 0)

    const stay = group('')
    const still = new Set(links)
    for (const l of moved) still.delete(l)
    for (const l of still) stay.append(piece(l.to, l.i, l.n))
    const out = group('')
    for (const r of rest(from)) out.append(piece(...r))
    const into = group('')
    for (const r of rest(to)) into.append(piece(...r))
    const fly = group('')
    for (const l of flying) {
      const a = l.from.gs[l.j]
      const b = l.to.gs[l.i]
      const e = piece(l.to, l.i, l.n)
      e.style.willChange = 'transform'
      fly.append(e)
      from0(e.animate(
        [{ transform: `translate(${px(a.x - b.x)},${px(a.y - b.y)}) scale(${l.from.size / l.to.size})` }, { transform: 'translate(0px,0px) scale(1)' }],
        { duration, easing: MOVE, fill: 'both' },
      ), passed)
    }
    if (depth) {
      // 1つずつ少しずらして、行からあふれるように出す（戻る時は行へ集める）
      const box = depth.opening ? into : out
      const runs = rest(depth.opening ? to : from)
      ;[...box.children].forEach((e, i) => {
        const away = { transform: inRow(runs[i][0].gs[runs[i][1]], depth.row) }
        const home = { transform: 'translate(0px,0px) scale(1)' }
        const o = { duration: duration * (depth.opening ? 0.86 : 0.8), delay: depth.opening ? Math.min(i * 5, duration * 0.13) : 0, easing: MOVE, fill: 'both' as const }
        from0(e.animate(depth.opening ? [away, home] : [home, away], o), passed)
      })
    }
    const late = depth?.opening ? 0.12 : 0.2
    const nextLeave = from0(out.animate([{ opacity: 1 }, { opacity: 0 }], { duration: duration * (depth && !depth.opening ? 0.55 : 0.28), easing: 'ease-out', fill: 'both' }), faded)
    const nextLead = from0(into.animate([{ opacity: 0 }, { opacity: 0, offset: late }, { opacity: 1, offset: depth?.opening ? 0.62 : 0.9 }, { opacity: 1 }], { duration, fill: 'both' }), passed)

    clear()
    lead = nextLead
    leave = nextLeave
    lead.onfinish = end
    layers = [out, stay, into, fly]
    covered = targets
    for (const e of targets) e.classList.add('glyphs-on')
    document.body.append(...layers)
  }
  stop = end
  run()
  return () => {
    if (stop === end) run()
  }
}
