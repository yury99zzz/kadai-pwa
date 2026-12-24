// 折りたたみの開閉。summary を押すと、下の物が滑って場所を空け、その間から中身が見えてくる。閉じる時は逆。
//
// 高さは動かさない（1コマごとに組み直しになり、iPhone でカクつく）。先に開閉を済ませてから、
// ・下の物：前に見えていた場所から、今の場所へ滑らせる
// ・中身：写しを枠に入れ、枠と中身を逆向きに動かす。中身は止まったまま、枠の下の端だけが動いて見える
// どちらも transform だけで、同じ時間・同じ曲線なので、すき間も重なりも出ない
const MOVE = 'cubic-bezier(.4,.1,.12,1)'
const OPEN = 440
const CLOSE = 380

type Running = { details: HTMLDetailsElement; clip: HTMLElement; jobs: Animation[]; layers: HTMLElement[] }
let now: Running | null = null

/** 途中の開閉をすぐ終わらせる（画面が変わる時など） */
export function stopFold(): void {
  now?.jobs.forEach((a) => a.cancel())
  now?.layers.forEach((l) => l.remove())
  now = null
}

const still = () => typeof matchMedia !== 'function' || matchMedia('(prefers-reduced-motion: reduce)').matches || !Element.prototype.animate
const y = (n: number) => `translateY(${n.toFixed(2)}px)`

/** el より下（上）に並ぶ物を、画面全体の枠まで順にたどって集める */
function around(el: Element, side: 'nextElementSibling' | 'previousElementSibling'): HTMLElement[] {
  const out: HTMLElement[] = []
  for (let n: Element | null = el; n && !n.classList.contains('app') && n !== document.body; n = n.parentElement)
    for (let s = n[side]; s; s = s[side]) if (s instanceof HTMLElement && s.tagName !== 'SUMMARY' && getComputedStyle(s).position !== 'fixed') out.push(s)
  return out
}

function layer(host: Element, box: DOMRect, node: HTMLElement): HTMLElement {
  const l = document.createElement('div')
  l.setAttribute('aria-hidden', 'true')
  // 親と同じクラスを付けて、写しにも同じ見た目の決まりが当たるようにする
  l.className = `${host.className} fold-layer`
  for (const e of [node, ...node.querySelectorAll('[id],[data-m],[data-row]')]) for (const a of ['id', 'data-m', 'data-row']) e.removeAttribute(a)
  l.append(node)
  l.style.cssText = `left:0;top:0;width:${box.width}px;height:${box.height}px`
  host.append(l)
  const at = l.getBoundingClientRect()
  l.style.left = `${box.left - at.left}px`
  l.style.top = `${box.top - at.top}px`
  return l
}

/** change で details の開閉（または中身の量）が変わる時の動き。change はその場で画面を書き換えること */
export function fold(details: HTMLDetailsElement, change: () => void): void {
  const head = details.querySelector(':scope > summary')
  const host = details.parentElement
  if (still() || !head || !host) {
    stopFold()
    return change()
  }
  // 動いている途中で押された時は、今見えている所から続ける
  const below = around(details, 'nextElementSibling')
  const was = new Map(below.map((e) => [e, e.getBoundingClientRect()]))
  const seenNow = now?.details === details ? Math.max(0, now.clip.getBoundingClientRect().bottom - head.getBoundingClientRect().bottom) : null
  stopFold()
  const body = () => (details.open ? details.getBoundingClientRect().bottom - head.getBoundingClientRect().bottom : 0)
  const wasOpen = details.open
  const v0 = seenNow ?? body()
  const copy0 = wasOpen ? (details.cloneNode(true) as HTMLElement) : null
  const height0 = body()
  const scroll0 = scrollY
  const links = below.filter((e) => e.parentElement === host).map((e) => ({ e, copy: e.cloneNode(true) as HTMLElement }))
  change()
  const v1 = body()
  if (Math.abs(v1 - v0) < 1) return
  const opening = v1 > v0
  const timing: KeyframeAnimationOptions = { duration: opening ? OPEN : CLOSE, easing: MOVE }
  const jobs: Animation[] = []
  const layers: HTMLElement[] = []
  const slide = (e: Element, from: number) => {
    if (Math.abs(from) >= 1) jobs.push(e.animate([{ transform: y(from) }, { transform: y(0) }], timing))
  }

  // 短くなってスクロールの位置が詰まった分。上の物も一緒に滑らせる
  const slip = scrollY - scroll0
  // 写し（閉じる時は閉じる前の中身、開く時は今の中身）
  const h = head.getBoundingClientRect()
  const full = details.open ? v1 : height0
  const copy = details.open ? (details.cloneNode(true) as HTMLElement) : copy0!
  const clip = layer(host, new DOMRect(h.left, h.bottom, h.width, full), copy)
  layers.push(clip)
  copy.style.margin = '0'
  copy.style.transform = y(-h.height)
  const copyHead = copy.querySelector<HTMLElement>(':scope > summary')!
  copyHead.style.visibility = 'hidden'
  const lift = copyHead.getBoundingClientRect().top - h.top
  jobs.push(
    clip.animate([{ transform: y(v0 - full + slip) }, { transform: y(v1 - full) }], timing),
    copy.animate([{ transform: y(full - v0 - h.height - lift) }, { transform: y(full - v1 - h.height - lift) }], timing),
  )
  if (details.open) for (const e of details.children) if (e !== head) jobs.push(e.animate([{ opacity: 0 }, { opacity: 0 }], timing.duration as number))

  // 閉じる時は、戻ってくる物（最新の資料への近道）と重なる最後だけ、中身を薄くする
  if (!details.open) jobs.push(copy.animate([{ opacity: 1 }, { opacity: 1, offset: 0.3 }, { opacity: 0, offset: 0.65 }, { opacity: 0 }], timing.duration as number))

  for (const e of around(details, 'nextElementSibling')) {
    if (e === clip) continue
    const a = was.get(e)
    const b = e.getBoundingClientRect()
    if (a?.height && b.height) {
      if (Math.min(a.top, b.top) < innerHeight && Math.max(a.bottom, b.bottom) > 0) slide(e, a.top - b.top)
    } else if (b.height) jobs.push(e.animate([{ opacity: 0 }, { opacity: 0, offset: 0.55 }, { opacity: 1 }], timing.duration as number))
  }
  // 開くと隠れる物（最新の資料への近道）は、その場で消える
  for (const { e, copy: c } of links) {
    const a = was.get(e)!
    if (!a.height || e.getBoundingClientRect().height) continue
    const l = layer(host, a, c)
    layers.push(l)
    jobs.push(l.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 140, fill: 'forwards' }))
  }
  if (Math.abs(slip) >= 1) for (const e of [details, ...around(details, 'previousElementSibling')]) slide(e, slip)

  const run: Running = { details, clip, jobs, layers }
  now = run
  jobs[0].onfinish = () => {
    if (now === run) stopFold()
  }
}

if (typeof document !== 'undefined')
  document.addEventListener('click', (e) => {
    const t = e.target as Element
    const head = t.closest?.('summary')
    const d = head?.parentElement
    if (e.defaultPrevented || !(d instanceof HTMLDetailsElement) || t.closest('a,button,input,select,label')) return
    e.preventDefault()
    fold(d, () => {
      d.open = !d.open
    })
  })
