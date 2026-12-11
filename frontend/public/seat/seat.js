// せーので席決め（spec「席決めページ」）。ログイン不要。メンバー13人で固定・幹事なし。サーバーは /api/seat。
// 自分の名前を選ぶと合言葉がもらえる。この端末の localStorage にだけ置く（URL には載せない）。
;(() => {
  'use strict'
  const $ = (id) => document.getElementById(id)
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
  const views = ['board', 'v-who', 'v-result', 'v-turn', 'v-done', 'v-people']
  const POLL_MS = 1500
  const KEY = 'seat:token'
  const TOP = 7 // 上の列の席の数（残りは下の列）

  let token = ''
  let state = null
  let timer = null
  let busy = false
  let lastRound = 0
  let fresh = new Set()

  const store = {
    get() { try { return localStorage.getItem(KEY) || '' } catch { return '' } },
    set(v) { try { localStorage.setItem(KEY, v) } catch { /* 保存できなくても続ける */ } },
    del() { try { localStorage.removeItem(KEY) } catch { /* なし */ } },
  }

  // 中身が変わった所だけ描き直す（押そうとしたボタンが他人の操作で入れ替わらないように）
  const drawn = {}
  function put(id, html) { if (drawn[id] !== html) { $(id).innerHTML = html; drawn[id] = html } }
  function show(ids) { for (const v of views) $(v).hidden = !ids.includes(v) }
  function err(msg) { const e = $('err'); e.textContent = msg || ''; e.hidden = !msg }
  function forget() { token = ''; store.del() }

  async function api(path, body) {
    const res = await fetch('/api/seat' + path, {
      method: body ? 'POST' : 'GET',
      headers: { 'Content-Type': 'application/json', ...(token ? { 'X-Seat-Token': token } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store',
    })
    let data = null
    try { data = await res.json() } catch { /* 空 */ }
    if (!res.ok) {
      const e = new Error((data && typeof data.detail === 'string' && data.detail) || `通信に失敗しました（${res.status}）`)
      e.status = res.status
      throw e
    }
    return data
  }

  const short = (n) => (n.length > 5 ? n.slice(0, 4) + '…' : n)

  // ---- 描画 ----
  function render() {
    const s = state
    if (!s) return
    const me = s.me
    const rest = s.players.filter((p) => p.seat === null)
    const ready = rest.filter((p) => p.ready).length
    $('round').textContent = s.phase === 'done' ? '全員決定' : `ターン ${s.round}・残り ${rest.length}人`

    // 盤面（上 1〜7、下 8〜13）
    const owner = {}
    for (const p of s.players) if (p.seat !== null) owner[p.seat] = p
    const clashSeats = new Set(s.phase === 'playing' ? (s.last_result?.clashes || []).map((c) => c.seat) : [])
    if (s.round !== lastRound || s.phase === 'done') {
      fresh = new Set((s.last_result?.confirmed || []).map((c) => c.seat))
      lastRound = s.round
    }
    const cell = (n) => {
      const o = owner[n]
      const cls = ['seat', o ? 'on' : '', o && o.me ? 'mine' : '', fresh.has(n) ? 'new' : '', !o && clashSeats.has(n) ? 'clash' : ''].join(' ')
      return `<div class="${cls}"><b>${n}</b><span>${o ? esc(short(o.name)) : (clashSeats.has(n) ? 'かぶり' : '')}</span></div>`
    }
    const nums = Array.from({ length: s.seats }, (_, i) => i + 1)
    put('side-top', nums.slice(0, TOP).map(cell).join(''))
    put('side-bottom', nums.slice(TOP).map(cell).join(''))

    // 前のターンの結果（全員がレディになって初めて、誰が何番を選んだか出る）
    const r = s.last_result
    if (r) {
      put('v-result', `<h2>ターン ${r.round} の結果</h2>`
        + (r.confirmed.length ? `<p class="hit">決定：${r.confirmed.map((c) => `${c.seat}番 ${esc(c.name)}`).join('、')}</p>` : '<p class="mute">このターンで決まった人はいません</p>')
        + (r.clashes.length ? `<p class="miss">かぶり：${r.clashes.map((c) => `${c.seat}番（${c.names.map(esc).join('・')}）`).join('、')}</p>` : '')
        + `<div class="picks mute">${r.picks.map((p) => `<span>${esc(p.name)}→${p.seat}</span>`).join('')}</div>`)
    }

    // みんなの状況
    const status = (p) => p.seat !== null ? `<small class="seat-no">${p.seat}番</small>`
      : !p.joined ? '<small>まだ開いていません</small>'
        : p.ready ? '<small class="ok">レディ</small>' : '<small>選んでいます…</small>'
    put('v-people', `<h2>みんな（レディ ${ready} / ${rest.length}人）</h2><ul class="people">${s.players.map((p) => `<li><span>${esc(p.name)}${p.me ? '<span class="tag">あなた</span>' : ''}</span>${status(p)}</li>`).join('')}</ul>`)

    const extra = r ? ['v-result'] : []

    // まだ名前を選んでいない
    if (!me) {
      put('names', s.players.map((p) => `<button class="name${p.joined ? ' in' : ''}" data-who="${p.id}" type="button">${p.joined ? `<span>${esc(p.name)}<br><small>参加中</small></span>` : esc(p.name)}</button>`).join(''))
      show(['v-who', 'board', ...extra, 'v-people'])
      return
    }

    if (s.phase === 'done') {
      const rows = s.players.filter((p) => p.seat !== null).sort((a, b) => a.seat - b.seat)
      put('v-done', `<h2>全員の席が決まりました（${s.history.length}ターン）</h2>`
        + `<div class="final">${rows.map((p) => `<b>${p.seat}</b><span>${esc(p.name)}${p.me ? '（あなた）' : ''}</span>`).join('')}</div>`
        + '<div class="row"><button class="small" id="copy-result" type="button">結果をコピー</button><span class="mute" id="copied2" aria-live="polite"></span></div>'
        + '<div class="row"><button class="small" id="reset" type="button">もう一回やる</button></div>')
      show(['board', 'v-done', ...extra])
      return
    }

    // 自分の番号選び
    let turn = `<h2>${esc(me.name)}さん・ターン ${s.round}</h2>`
    if (me.seat !== null) {
      turn += `<p class="hit">あなたは ${me.seat}番 に決まりました。</p><p class="mute">ほかの人が決まるまで待ってください。</p>`
    } else {
      const ok = new Set(me.allowed)
      turn += `<p class="mute">空いている席から番号を選んで「レディ」。${me.tried.length ? '<b>線を引いた番号は前にかぶったので選べません。</b>' : ''}</p>`
        + `<div class="chips">${s.free.map((n) => {
          const no = !ok.has(n)
          return `<button class="chip${me.pick === n ? ' sel' : ''}${no ? ' no' : ''}" data-seat="${n}" type="button" aria-pressed="${me.pick === n}"${me.ready || no ? ' disabled' : ''}${no ? ` aria-label="${n}（前にかぶったので選べません）"` : ''}>${n}</button>`
        }).join('')}</div>`
        + (me.ready
          ? `<button class="big off" id="unready" type="button">レディを取り消す（${me.pick}番を選択中）</button>`
          : `<button class="big" id="ready" type="button"${me.pick === null ? ' disabled' : ''}>${me.pick === null ? '番号を選んでください' : `${me.pick}番でレディ`}</button>`)
        + '<p class="mute" style="margin-top:10px">全員そろったら自動で判定します（みんなの状況は下）。</p>'
        + '<div class="row"><button class="link" id="release" type="button">名前を間違えた（選び直す）</button></div>'
    }
    put('v-turn', turn)
    show(['board', 'v-turn', ...extra, 'v-people'])
  }

  // ---- 通信 ----
  async function refresh() {
    if (busy) return
    try {
      const s = await api('/game')
      if (token && !s.me) {
        // サーバーの再起動か、別の端末で同じ名前が選ばれた
        forget()
        err('この端末の名前が外れました。もう一度、自分の名前を選んでください。')
      } else if ($('err').textContent.startsWith('通信')) err('')
      if (!state || s.version !== state.version || !!s.me !== !!state.me) { state = s; render() }
    } catch {
      err('通信が不安定です。自動でつなぎ直します…')
    }
  }
  function poll() { stop(); if (!document.hidden) timer = setInterval(refresh, POLL_MS) }
  function stop() { if (timer) clearInterval(timer); timer = null }

  async function act(path, body, after) {
    if (busy) return
    busy = true
    try {
      state = await api(path, body || {})
      if (after) after()
      render(); err('')
    } catch (e) {
      err(e.message)
      if (e.status === 403) forget()
    } finally { busy = false; refresh() }
  }

  async function claim(id, takeover) {
    if (busy) return
    busy = true
    let ask = false
    try {
      const d = await api('/claim', { player_id: id, takeover })
      token = d.token; store.set(token); state = d.state; err(''); render()
    } catch (e) {
      if (e.status === 409 && !takeover) ask = true
      else err(e.message)
    } finally { busy = false }
    if (ask) {
      const p = state.players.find((x) => x.id === id)
      if (confirm(`${p.name}さんは別の端末で参加中です。\nあなたが${p.name}さん本人で、端末やブラウザを変えた時だけ「OK」を押してください（前の端末は外れます）。`)) claim(id, true)
    }
  }

  document.addEventListener('click', (e) => {
    const t = e.target.closest('button')
    if (!t) return
    if (t.id === 'copy-url') {
      const url = `${location.origin}/seat/`
      navigator.clipboard.writeText(url).then(() => { $('copied').textContent = 'コピーしました' }, () => { $('copied').textContent = `コピーできませんでした：${url}` })
      return
    }
    if (!state) return
    if (t.dataset.who) {
      claim(Number(t.dataset.who), false)
    } else if (t.dataset.seat) {
      const n = Number(t.dataset.seat)
      act('/pick', { seat: state.me.pick === n ? null : n, ready: false })
    } else if (t.id === 'ready') {
      act('/pick', { seat: state.me.pick, ready: true })
    } else if (t.id === 'unready') {
      act('/pick', { seat: state.me.pick, ready: false })
    } else if (t.id === 'release') {
      if (confirm('名前を外して、選び直しますか？')) act('/release', {}, forget)
    } else if (t.id === 'reset') {
      if (confirm('全員の席を消して、同じメンバーでもう一回やりますか？')) act('/reset')
    } else if (t.id === 'copy-result') {
      const text = state.players.filter((p) => p.seat !== null).sort((a, b) => a.seat - b.seat).map((p) => `${p.seat}番：${p.name}`).join('\n')
      navigator.clipboard.writeText(text).then(() => { $('copied2').textContent = 'コピーしました' }, () => { $('copied2').textContent = 'コピーできませんでした' })
    }
  })

  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); else { refresh(); poll() } })
  token = store.get()
  refresh()
  poll()
})()
