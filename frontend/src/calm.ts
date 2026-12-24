// 画面が動いている間は、届いたデータを待たせる。
// 動きの途中で中身を描き直すと、その間だけ絵が止まり、動きが飛んで速く見える（開いた直後に起きやすい）。

let moving = false
let timer: ReturnType<typeof setTimeout> | undefined
let waiting: (() => void)[] = []

/** 動き始めた。ms は、終わりの知らせが来なかった時に待つのをやめるまでの長さ */
export function hold(ms: number): void {
  moving = true
  clearTimeout(timer)
  timer = setTimeout(release, ms)
}

/** 動き終わった。待たせていた分を、まとめて1回で反映する */
export function release(): void {
  moving = false
  clearTimeout(timer)
  const go = waiting
  waiting = []
  for (const f of go) f()
}

/** 動き終わるまで待つ。まだ「読み込み中」しか出ていない画面では待たせない */
export function calm(): Promise<void> {
  if (!moving || document.querySelector('.app:not(.copy) .loading')) return Promise.resolve()
  return new Promise((r) => waiting.push(r))
}
