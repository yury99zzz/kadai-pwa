// せーので席決め（spec「席決めページ」）。ログイン不要。サーバーは /api/seat。
// 部屋コードは URL の #コード、参加者の合言葉はこの端末の localStorage にだけ置く（URL には載せない）。
;(() => {
  'use strict'
  const $ = (id) => document.getElementById(id)
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
  const views = ['v-create', 'v-join', 'v-lobby', 'v-result', 'v-turn', 'v-done', 'v-host', 'board']
  const POLL_MS = 1500

  let code = ''
  let token = ''
  let state = null
  let timer = null
  let busy = false
  let lastRound = 0
  let fresh = new Set()

  const store = {
    get(k) { try { return localStorage.getItem(k) || '' } catch { return '' } },
    set(k, v) { try { localStorage.setItem(k, v) } catch { /* 保存できなくても続ける */ } },
    del(k) { try { localStorage.removeItem(k) } catch { /* なし */ } },
  }

  function show(...ids) { for (const v of views) $(v).hidden = !ids.includes(v) }
  function err(msg) { const e = $('err'); e.textContent = msg || ''; e.hidden = !msg }

  async function api(path, opts = {}) {
    const res = await fetch('/api/seat' + path, {
      method: opts.body ? 'POST' : (opts.method || 'GET'),
      headers: { 'Content-Type': 'application/json', ...(token ? { 'X-Seat-Token': token } : {}) },
      body: opts.body ? JSON.stringify(opts.body) : undefined,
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

  function readHash() { return (location.hash || '').replace(/^#/, '').toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 12) }
  function shareUrl() { return `${location.origin}/seat/#${code}` }

  // ---- 描画 ----
  function render() {
    const s = state
    if (!s) return
    const me = s.me
    const byId = Object.fromEntries(s.players.map((p) => [p.id, p]))
    const rest = s.players.filter((p) => p.seat === null)
    $('round').textContent = s.phase === 'lobby' ? `参加 ${s.players.length} / ${s.seats}人`
      : s.phase === 'done' ? '全員決定' : `ターン ${s.round}・残り ${rest.length}人`

    if (s.phase === 'lobby') {
      show('v-lobby')
      $('share').value = shareUrl()
      $('lobby-people').innerHTML = s.players.map((p) => `<li><span>${esc(p.name)}${p.host ? '<span class="tag">幹事</span>' : ''}${p.me ? '<span class="tag">あなた</span>' : ''}</span>${me.host && !p.host ? `<button class="small" data-kick="${esc(p.id)}" type="button">外す</button>` : ''}</li>`).join('')
      $('lobby-host').innerHTML = me.host
        ? `<button class="big" id="start" type="button" ${s.players.length < 2 ? 'disabled' : ''}>この ${s.players.length}人で開始する</button><p class="mute">席は ${s.seats}席。人数が席より少なければ、空いた席が残ります。</p>`
        : '<p class="mute">幹事が開始するまで、この画面のまま待ってください。</p>'
      return
    }

    // 盤面
    const owner = {}
    for (const p of s.players) if (p.seat !== null) owner[p.seat] = p
    const clashSeats = new Set((s.last_result?.clashes || []).map((c) => c.seat))
    if (s.round !== lastRound) {
      fresh = new Set((s.last_result?.confirmed || []).map((c) => c.seat))
      lastRound = s.round
    }
    $('board').innerHTML = Array.from({ length: s.seats }, (_, i) => i + 1).map((n) => {
      const o = owner[n]
      const cls = ['seat', o ? 'on' : '', o && o.me ? 'mine' : '', fresh.has(n) ? 'new' : '', !o && clashSeats.has(n) && s.phase === 'playing' ? 'clash' : ''].join(' ')
      return `<div class="${cls}"><b>${n}</b><span>${o ? esc(o.name.length > 6 ? o.name.slice(0, 6) + '…' : o.name) : (clashSeats.has(n) && s.phase === 'playing' ? 'かぶり' : '')}</span></div>`
    }).join('')

    // 前のターンの結果（全員がレディになって初めて、誰が何番を選んだか出る）
    const r = s.last_result
    if (r) {
      $('v-result').innerHTML = `<h2>ターン ${r.round} の結果</h2>`
        + (r.confirmed.length ? `<p class="hit">決定：${r.confirmed.map((c) => `${c.seat}番 ${esc(c.name)}`).join('、')}</p>` : '<p class="mute">このターンで決まった人はいません</p>')
        + (r.clashes.length ? `<p class="miss">かぶり：${r.clashes.map((c) => `${c.seat}番（${c.names.map(esc).join('・')}）`).join('、')}</p>` : '')
        + `<div class="picks mute">${r.picks.map((p) => `<span>${esc(p.name)}→${p.seat}</span>`).join('')}</div>`
    }

    if (s.phase === 'done') {
      show('board', 'v-done', ...(r ? ['v-result'] : []), ...(me.host ? ['v-host'] : []))
      const rows = s.players.filter((p) => p.seat !== null).sort((a, b) => a.seat - b.seat)
      $('v-done').innerHTML = `<h2>全員の席が決まりました（${s.history.length}ターン）</h2>`
        + `<div class="final">${rows.map((p) => `<b>${p.seat}</b><span>${esc(p.name)}${p.me ? '（あなた）' : ''}</span>`).join('')}</div>`
        + '<div class="row"><button class="small" id="copy-result" type="button">結果をコピー</button><span class="mute" id="copied2" aria-live="polite"></span></div>'
      renderHost(s, rest)
      return
    }

    // 自分の番号選び
    const ready = rest.filter((p) => p.ready).length
    let turn = `<h2>ターン ${s.round}</h2>`
    if (me.seat !== null) {
      turn += `<p class="hit">あなたは ${me.seat}番 に決まりました。</p><p class="mute">ほかの人が決まるまで待ってください（レディ ${ready} / ${rest.length}人）。</p>`
    } else {
      turn += `<p class="mute">空いている席から番号を選んで「レディ」。残りの全員がレディになったら、いっせいに判定します。</p>`
        + `<div class="chips">${s.free.map((n) => `<button class="chip${me.pick === n ? ' sel' : ''}" data-seat="${n}" type="button" aria-pressed="${me.pick === n}" ${me.ready ? 'disabled' : ''}>${n}</button>`).join('')}</div>`
        + (me.ready
          ? `<button class="big off" id="unready" type="button">レディを取り消す（${me.pick}番を選択中）</button>`
          : `<button class="big" id="ready" type="button" ${me.pick === null ? 'disabled' : ''}>${me.pick === null ? '番号を選んでください' : `${me.pick}番でレディ`}</button>`)
    }
    turn += `<p class="mute" style="margin-top:14px">レディ ${ready} / ${rest.length}人</p><ul class="people">${rest.map((p) => `<li><span>${esc(p.name)}${p.me ? '<span class="tag">あなた</span>' : ''}</span><small class="${p.ready ? 'ok' : ''}">${p.ready ? 'レディ' : '選んでいます…'}</small></li>`).join('')}</ul>`
    $('v-turn').innerHTML = turn
    show('board', 'v-turn', ...(r ? ['v-result'] : []), ...(me.host ? ['v-host'] : []))
    renderHost(s, rest)
    void byId
  }

  function renderHost(s, rest) {
    if (!s.me.host) return
    const kick = s.phase === 'playing' ? rest.filter((p) => !p.host && !p.ready) : []
    $('v-host').innerHTML = '<h2>幹事のメニュー</h2>'
      + (kick.length ? `<p class="mute">抜けてしまった人がいて進まない時は、その人を外せます。</p><ul class="people">${kick.map((p) => `<li><span>${esc(p.name)}</span><button class="small" data-kick="${esc(p.id)}" type="button">外す</button></li>`).join('')}</ul>` : '')
      + '<div class="row"><button class="small" id="reset" type="button">同じメンバーで最初からやり直す</button></div>'
  }

  // ---- 通信 ----
  async function refresh() {
    if (!code || !token || busy) return
    try {
      const s = await api(`/rooms/${code}`)
      if (!state || s.version !== state.version) { state = s; render() }
      err('')
    } catch (e) {
      if (e.status === 404) { stop(); store.del('seat:' + code); state = null; err(e.message); location.hash = ''; boot() }
      else if (e.status === 403) { stop(); store.del('seat:' + code); token = ''; state = null; boot() }
      else err('通信が不安定です。自動でつなぎ直します…')
    }
  }
  function poll() { stop(); if (!document.hidden) timer = setInterval(refresh, POLL_MS) }
  function stop() { if (timer) clearInterval(timer); timer = null }

  async function act(path, body) {
    if (busy) return
    busy = true
    try {
      const s = await api(`/rooms/${code}${path}`, { body: body || {} })
      state = s; render(); err('')
    } catch (e) { err(e.message); refresh() } finally { busy = false }
  }

  // ---- 入口 ----
  async function boot() {
    code = readHash()
    token = code ? store.get('seat:' + code) : ''
    state = null
    lastRound = 0
    if (!code) {
      $('round').textContent = ''
      $('c-name').value = store.get('seat:name')
      show('v-create')
      return
    }
    if (!token) {
      $('round').textContent = ''
      $('j-info').textContent = `部屋 ${code} に参加します。`
      $('j-name').value = store.get('seat:name')
      show('v-join')
      return
    }
    await refresh()
    poll()
  }

  $('f-create').addEventListener('submit', async (e) => {
    e.preventDefault()
    const seats = parseInt($('c-seats').value, 10)
    const name = $('c-name').value.trim()
    try {
      const d = await api('/rooms', { body: { seats, name } })
      store.set('seat:' + d.code, d.token); store.set('seat:name', name)
      code = d.code; token = d.token; state = d.state
      history.replaceState(null, '', '#' + d.code)
      err(''); render(); poll()
    } catch (x) { err(x.message) }
  })

  $('f-join').addEventListener('submit', async (e) => {
    e.preventDefault()
    const name = $('j-name').value.trim()
    try {
      const d = await api(`/rooms/${code}/join`, { body: { name } })
      store.set('seat:' + d.code, d.token); store.set('seat:name', name)
      token = d.token; state = d.state
      err(''); render(); poll()
    } catch (x) { err(x.message) }
  })

  document.addEventListener('click', (e) => {
    const t = e.target.closest('button')
    if (!t || !state) return
    if (t.dataset.seat) {
      const n = Number(t.dataset.seat)
      act('/pick', { seat: state.me.pick === n ? null : n, ready: false })
    } else if (t.id === 'ready') {
      act('/pick', { seat: state.me.pick, ready: true })
    } else if (t.id === 'unready') {
      act('/pick', { seat: state.me.pick, ready: false })
    } else if (t.id === 'start') {
      act('/start')
    } else if (t.dataset.kick) {
      act('/kick', { player_id: t.dataset.kick })
    } else if (t.id === 'reset') {
      act('/reset')
    } else if (t.id === 'copy') {
      navigator.clipboard.writeText(shareUrl()).then(() => { $('copied').textContent = 'コピーしました' }, () => { $('share').select(); $('copied').textContent = 'コピーできませんでした。選択されたURLを長押しでコピーしてください' })
    } else if (t.id === 'copy-result') {
      const text = state.players.filter((p) => p.seat !== null).sort((a, b) => a.seat - b.seat).map((p) => `${p.seat}番：${p.name}`).join('\n')
      navigator.clipboard.writeText(text).then(() => { $('copied2').textContent = 'コピーしました' }, () => { $('copied2').textContent = 'コピーできませんでした' })
    }
  })

  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); else if (token) { refresh(); poll() } })
  window.addEventListener('hashchange', () => { stop(); boot() })
  boot()
})()
