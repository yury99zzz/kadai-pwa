// せーので席決め（spec「席決めページ」）。ログイン不要・幹事なし。サーバーは /api/seat。
// 招待URLは /seat/#部屋コード.合言葉。合言葉と参加者の印はヘッダで送り、URL のパスやクエリには載せない。
;(() => {
  'use strict'
  const $ = (id) => document.getElementById(id)
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
  const views = ['v-create', 'v-join', 'v-lobby', 'board', 'v-info', 'v-turn', 'v-result', 'v-done', 'v-intel', 'v-prev']
  const POLL_MS = 1500

  let code = ''
  let key = ''
  let token = ''
  let state = null
  let timer = null
  let busy = false
  let deadline = null // 制限時間の締め切り（この端末の時計）
  let focus = null // 盤面で押した席
  let lastRound = 0
  let fresh = new Set()

  const store = {
    get(k) { try { return localStorage.getItem(k) || '' } catch { return '' } },
    set(k, v) { try { localStorage.setItem(k, v) } catch { /* 保存できなくても続ける */ } },
    del(k) { try { localStorage.removeItem(k) } catch { /* なし */ } },
  }

  // 中身が変わった所だけ描き直す（押そうとしたボタンが他人の操作で入れ替わらないように）
  const drawn = {}
  function put(id, html) { if (drawn[id] !== html) { $(id).innerHTML = html; drawn[id] = html } }
  function show(ids) { for (const v of views) $(v).hidden = !ids.includes(v) }
  function err(msg) { const e = $('err'); e.textContent = msg || ''; e.hidden = !msg }

  async function api(path, body) {
    const headers = { 'Content-Type': 'application/json' }
    if (key) headers['X-Seat-Key'] = key
    if (token) headers['X-Seat-Token'] = token
    const res = await fetch('/api/seat' + path, { method: body ? 'POST' : 'GET', headers, body: body ? JSON.stringify(body) : undefined, cache: 'no-store' })
    let data = null
    try { data = await res.json() } catch { /* 空 */ }
    if (!res.ok) {
      const e = new Error((data && typeof data.detail === 'string' && data.detail) || `通信に失敗しました（${res.status}）`)
      e.status = res.status
      throw e
    }
    return data
  }

  function readHash() {
    const m = (location.hash || '').replace(/^#/, '').match(/^([A-Za-z0-9]{6})\.([A-Za-z0-9_-]{8,})$/)
    return m ? [m[1].toUpperCase(), m[2]] : ['', '']
  }
  const inviteUrl = () => `${location.origin}/seat/#${code}.${key}`
  const short = (n) => (n.length > 5 ? n.slice(0, 4) + '…' : n)

  // 席の並び：上下の同じ位置が向かい、左右が隣
  function around(s, n) {
    const top = s.top, bot = s.bottom
    const row = top.includes(n) ? top : bot
    const other = row === top ? bot : top
    const i = row.indexOf(n)
    return { side: [row[i - 1], row[i + 1]].filter(Boolean), front: other[i] }
  }

  // ---- 描画 ----
  function render() {
    const s = state
    if (!s) return
    const me = s.me
    const byId = Object.fromEntries(s.players.map((p) => [p.id, p]))
    const rest = s.players.filter((p) => p.seat === null)
    const ready = rest.filter((p) => p.ready).length
    $('round').textContent = s.phase === 'lobby' ? `参加 ${s.players.length} / ${s.size}人`
      : s.phase === 'done' ? '全員決定' : `ターン ${s.round}・残り ${rest.length}人`
    deadline = s.seconds_left == null ? null : Date.now() + s.seconds_left * 1000
    tick()

    if (!me) {
      $('j-info').textContent = s.phase === 'lobby'
        ? `部屋 ${s.code}（${s.players.length} / ${s.size}人）に参加します。`
        : `部屋 ${s.code} はもう始まっています。参加した時と同じ名前を入れると戻れます。`
      put('v-intel', intel(s, byId))
      show(['v-join', ...(s.phase === 'lobby' ? [] : ['board', 'v-intel'])])
      if (s.phase !== 'lobby') drawBoard(s)
      return
    }

    if (s.phase === 'lobby') {
      put('v-lobby', `<h2>みんなを待っています（${s.players.length} / ${s.size}人）</h2>`
        + '<p class="mute">この招待URLをLINEなどで送ってください。人数がそろったら自動で始まります。</p>'
        + `<div class="share"><input id="share" readonly aria-label="招待URL" value="${esc(inviteUrl())}"><button class="small" id="copy" type="button">コピー</button></div><p class="mute" id="copied" aria-live="polite"></p>`
        + `<ul class="people">${s.players.map((p) => `<li><span>${esc(p.name)}${p.me ? '<span class="tag">あなた</span>' : ''}</span></li>`).join('')}</ul>`
        + `<div class="row"><button class="small" id="start" type="button"${s.players.length < 2 ? ' disabled' : ''}>今いる ${s.players.length}人で始める</button><button class="link" id="leave" type="button">名前を間違えた（抜ける）</button></div>`)
      show(['v-lobby'])
      return
    }

    drawBoard(s)
    put('v-info', seatInfo(s, byId))
    put('v-intel', intel(s, byId))
    put('v-result', lastResult(s, byId))
    put('v-prev', s.prev_final ? `<details><summary>前回の結果</summary><div class="final">${s.prev_final.map((p) => `<b>${p.seat}</b><span>${esc(p.name)}</span>`).join('')}</div></details>` : '')
    const base = ['board', ...(focus ? ['v-info'] : []), ...(s.history.length ? ['v-result'] : []), 'v-intel', ...(s.prev_final ? ['v-prev'] : [])]

    if (s.phase === 'done') {
      const rows = s.players.filter((p) => p.seat !== null).sort((a, b) => a.seat - b.seat)
      const seatOf = Object.fromEntries(rows.map((p) => [p.seat, p.name]))
      put('v-done', `<h2>全員の席が決まりました（${s.history.length}ターン）</h2>`
        + `<div class="final">${rows.map((p) => { const a = around(s, p.seat); return `<b>${p.seat}</b><span>${esc(p.name)}${p.me ? '（あなた）' : ''}<small class="mute">　向かい：${a.front ? esc(seatOf[a.front] || '') : 'なし'}</small></span>` }).join('')}</div>`
        + '<div class="row"><button class="small" id="copy-result" type="button">結果をコピー</button><span class="mute" id="copied2" aria-live="polite"></span></div>'
        + '<div class="row"><button class="small" id="reset" type="button">同じメンバーでもう一回</button></div>')
      show(['v-done', ...base])
      return
    }

    // 自分の番号選び
    let turn = `<h2>${esc(me.name)}さん・ターン ${s.round}</h2>`
    if (me.seat !== null) {
      turn += `<p class="hit">あなたは ${me.seat}番 に決まりました。</p><p class="mute">ほかの人が決まるまで待ってください（レディ ${ready} / ${rest.length}人）。作戦ボードで様子を見られます。</p>`
    } else {
      const ok = new Set(me.allowed)
      turn += `<div class="chips">${s.free.map((n) => {
        const no = !ok.has(n)
        return `<button class="chip${me.pick === n ? ' sel' : ''}${no ? ' no' : ''}" data-seat="${n}" type="button" aria-pressed="${me.pick === n}"${me.ready || no ? ' disabled' : ''}${no ? ` aria-label="${n}（前にかぶったので選べません）"` : ''}>${n}</button>`
      }).join('')}</div>`
        + (ok.size < s.free.length ? '<p class="mute">線の番号は前にかぶったので選べません。</p>' : '')
        + (me.chips > 0
          ? `<button class="toggle${me.chip ? ' on' : ''}" id="chip" type="button" aria-pressed="${me.chip}"${me.ready ? ' disabled' : ''}>強気チップを${me.chip ? '使う ✔' : '使わない'}<small>残り${me.chips}枚・かぶった時、強気が自分だけなら席を取れる</small></button>`
          : '<p class="mute">強気チップは使い切りました。</p>')
        + (me.ready
          ? `<button class="big off" id="unready" type="button">レディを取り消す（${me.pick}番${me.chip ? '・強気' : ''}）</button>`
          : `<button class="big" id="ready" type="button"${me.pick === null ? ' disabled' : ''}>${me.pick === null ? '番号を選んでください' : `${me.pick}番${me.chip ? '・強気' : ''}でレディ`}</button>`)
        + `<p class="mute" style="margin-top:8px">レディ ${ready} / ${rest.length}人。全員そろったら判定します。</p>`
    }
    put('v-turn', turn)
    show(['v-turn', ...base])
  }

  function drawBoard(s) {
    const owner = {}
    for (const p of s.players) if (p.seat !== null) owner[p.seat] = p
    if (s.round !== lastRound || s.phase === 'done') {
      const h = s.history[s.history.length - 1]
      fresh = new Set(h ? h.picks.filter((p) => p.result === 'ok' || p.result === 'win').map((p) => p.seat) : [])
      lastRound = s.round
    }
    const clash = new Set()
    const h = s.history[s.history.length - 1]
    if (h && s.phase === 'playing') for (const p of h.picks) if (p.result === 'clash' && !owner[p.seat]) clash.add(p.seat)
    const mePick = s.me && s.me.seat === null ? s.me.pick : null
    const cell = (n) => {
      const o = owner[n]
      const cls = ['seat', o ? 'on' : '', o && o.me ? 'mine' : '', fresh.has(n) ? 'new' : '', !o && clash.has(n) ? 'clash' : '', n === focus ? 'focus' : '', n === mePick ? 'picked' : ''].join(' ')
      return `<button class="${cls}" data-focus="${n}" type="button" aria-label="${n}番${o ? ' ' + esc(o.name) : ' 空き'}"><b>${n}</b><span>${o ? esc(short(o.name)) : (clash.has(n) ? 'かぶり' : '')}</span></button>`
    }
    const cols = `repeat(${s.top.length},minmax(0,72px))`
    put('side-top', s.top.map(cell).join(''))
    put('side-bottom', s.bottom.map(cell).join(''))
    $('side-top').style.gridTemplateColumns = cols
    $('side-bottom').style.gridTemplateColumns = cols
  }

  // 盤面で押した席のくわしい情報
  function seatInfo(s, byId) {
    if (!focus || focus > s.size) return ''
    const n = focus
    const owner = s.players.find((p) => p.seat === n)
    const a = around(s, n)
    const who = (x) => { const o = s.players.find((p) => p.seat === x); return `${x}番${o ? `（${esc(o.name)}）` : '（空き）'}` }
    const tried = []
    for (const h of s.history) for (const p of h.picks) if (p.seat === n && p.result !== 'ok' && p.result !== 'win') tried.push(`${esc(byId[p.id].name)}（T${h.round}）`)
    const banned = s.players.filter((p) => p.banned.includes(n)).map((p) => esc(p.name))
    return `<h2>${n}番 ${owner ? `<span class="hit">${esc(owner.name)}</span>` : '<span class="mute">空き</span>'}</h2>`
      + `<p>向かい：${a.front ? who(a.front) : 'なし'}　隣：${a.side.map(who).join('・') || 'なし'}</p>`
      + (tried.length ? `<p class="miss">ここで取れなかった人：${tried.join('、')}</p>` : '')
      + (!owner && banned.length ? `<p>今ここを選べない人：${banned.join('、')}</p>` : '')
      + '<button class="link" id="unfocus" type="button">閉じる</button>'
  }

  // 前のターンの結果
  function lastResult(s, byId) {
    const h = s.history[s.history.length - 1]
    if (!h) return ''
    const name = (p) => esc(byId[p.id].name)
    const ok = h.picks.filter((p) => p.result === 'ok').sort((a, b) => a.seat - b.seat)
    const win = h.picks.filter((p) => p.result === 'win')
    const seats = {}
    for (const p of h.picks) if (p.result === 'clash' || p.result === 'lose') (seats[p.seat] ||= []).push(p)
    const auto = h.picks.filter((p) => p.auto)
    return `<h2>ターン ${h.round} の結果</h2>`
      + (ok.length ? `<p class="hit">決定：${ok.map((p) => `${p.seat}番 ${name(p)}`).join('、')}</p>` : '')
      + (win.length ? `<p class="hit">強気で取った：${win.map((p) => `${p.seat}番 ${name(p)}`).join('、')}</p>` : '')
      + Object.entries(seats).map(([seat, ps]) => `<p class="miss">${seat}番でかぶり：${ps.map((p) => name(p) + (p.chip ? '（強気）' : '')).join('・')}${ps.some((p) => p.result === 'lose') ? ' → 強気の人に取られた' : ''}</p>`).join('')
      + (!ok.length && !win.length ? '<p class="mute">このターンで決まった人はいません</p>' : '')
      + (auto.length ? `<p class="mute">時間切れで自動：${auto.map(name).join('、')}</p>` : '')
  }

  // 作戦ボード：人 × ターン
  function intel(s, byId) {
    if (s.phase === 'lobby') return ''
    const turns = s.history.map((h) => h.round)
    const at = {}
    for (const h of s.history) for (const p of h.picks) at[`${p.id}:${h.round}`] = p
    const mark = { ok: '', win: '強', clash: '✕', lose: '✕' }
    const cellOf = (p, r) => {
      const x = at[`${p.id}:${r}`]
      if (!x) return '<td></td>'
      const title = { ok: '決定', win: '強気で決定', clash: 'かぶり', lose: '強気の人に取られた' }[x.result]
      return `<td class="r-${x.result}" title="${title}${x.chip ? '・強気' : ''}${x.auto ? '・自動' : ''}">${x.seat}${mark[x.result]}${x.chip && x.result !== 'win' ? '<sup>強</sup>' : ''}${x.auto ? '<sup>自</sup>' : ''}</td>`
    }
    const now = (p) => p.seat !== null ? `<td class="r-ok">${p.seat}</td>` : s.phase === 'playing' ? `<td class="${p.ready ? 'ready' : 'wait'}">${p.ready ? 'レディ' : '…'}</td>` : '<td></td>'
    const order = s.players // 参加した順のまま（自分の行を探しやすいように並びを変えない）
    return '<h2>作戦ボード</h2><p class="mute">✕＝かぶり　強＝強気チップ　自＝時間切れで自動。席を押すと、その席の情報が出ます。</p>'
      + '<div class="scroll"><table class="intel"><thead><tr><th>名前</th>'
      + turns.map((r) => `<th>T${r}</th>`).join('') + `<th>${s.phase === 'playing' ? `T${s.round}` : '席'}</th><th>選べない</th><th>強気</th></tr></thead><tbody>`
      + order.map((p) => `<tr${p.me ? ' class="me"' : ''}><th>${esc(p.name)}</th>${turns.map((r) => cellOf(p, r)).join('')}${now(p)}<td class="ban">${p.banned.join(',') || ''}</td><td>${'●'.repeat(p.chips)}${'○'.repeat(Math.max(0, s.chips_per_player - p.chips))}</td></tr>`).join('')
      + '</tbody></table></div>'
  }

  function tick() {
    const el = $('timer')
    if (deadline == null || !state || state.phase !== 'playing') { el.hidden = true; return }
    const left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
    el.hidden = false
    el.textContent = left > 0 ? `あと ${left}秒で、まだの人は自動で選ばれます` : 'まもなく判定します…'
  }
  setInterval(tick, 1000)

  // ---- 通信 ----
  async function refresh() {
    if (busy || !code) return
    try {
      const s = await api(`/rooms/${code}`)
      if (token && !s.me) {
        token = ''; store.del('seat:' + code)
        err('この端末は名前が外れました（別の端末で同じ名前が使われた可能性があります）。もう一度名前を入れてください。')
      } else if ($('err').textContent.startsWith('通信')) err('')
      if (!state || s.version !== state.version || !!s.me !== !!state.me || s.seconds_left !== state.seconds_left) { state = s; render() }
    } catch (e) {
      if (e.status === 404) { stop(); state = null; err(e.message); show([]) } else err('通信が不安定です。自動でつなぎ直します…')
    }
  }
  function poll() { stop(); if (!document.hidden) timer = setInterval(refresh, POLL_MS) }
  function stop() { if (timer) clearInterval(timer); timer = null }

  async function act(path, body, after) {
    if (busy) return
    busy = true
    try {
      const d = await api(`/rooms/${code}${path}`, body || {})
      if (after) after(d)
      else { state = d; render() }
      err('')
    } catch (e) {
      err(e.message)
      if (e.status === 403) { token = ''; store.del('seat:' + code) }
    } finally { busy = false; refresh() }
  }

  async function join(name, takeover) {
    if (busy) return
    busy = true
    let ask = false
    try {
      const d = await api(`/rooms/${code}/join`, { name, takeover })
      token = d.token; store.set('seat:' + code, token); store.set('seat:name', name)
      state = d.state; err(''); render()
    } catch (e) {
      if (e.status === 409 && !takeover && /もう参加しています/.test(e.message)) ask = true
      else err(e.message)
    } finally { busy = false }
    if (ask && confirm(`「${name}」さんはもう参加しています。\nあなたが本人で、端末やブラウザを変えた時だけ「OK」を押してください（前の端末は外れます）。`)) join(name, true)
  }

  // ---- 入口 ----
  function boot() {
    stop()
    ;[code, key] = readHash()
    token = code ? store.get('seat:' + code) : ''
    state = null; lastRound = 0; focus = null
    for (const k of Object.keys(drawn)) delete drawn[k]
    err('')
    if (!code) {
      $('round').textContent = ''
      $('c-name').value = store.get('seat:name')
      show(['v-create'])
      return
    }
    $('j-name').value = store.get('seat:name')
    refresh()
    poll()
  }

  $('f-create').addEventListener('submit', async (e) => {
    e.preventDefault()
    const size = parseInt($('c-size').value, 10)
    const name = $('c-name').value.trim()
    try {
      const d = await api('/rooms', { size, name })
      code = d.code; key = d.key; token = d.token
      store.set('seat:' + code, token); store.set('seat:name', name)
      history.replaceState(null, '', `#${code}.${key}`)
      state = d.state; err(''); render(); poll()
    } catch (x) { err(x.message) }
  })

  $('f-join').addEventListener('submit', (e) => {
    e.preventDefault()
    join($('j-name').value.trim(), false)
  })

  document.addEventListener('click', (e) => {
    const t = e.target.closest('button')
    if (!t) return
    if (t.id === 'new-room') { history.pushState(null, '', '/seat/index.html'); boot(); return }
    if (!state) return
    const me = state.me
    if (t.dataset.focus) {
      const n = Number(t.dataset.focus)
      focus = focus === n ? null : n
      render()
    } else if (t.id === 'unfocus') {
      focus = null; render()
    } else if (t.dataset.seat) {
      const n = Number(t.dataset.seat)
      act('/pick', { seat: me.pick === n ? null : n, chip: me.chip, ready: false })
    } else if (t.id === 'chip') {
      act('/pick', { seat: me.pick, chip: !me.chip, ready: false })
    } else if (t.id === 'ready') {
      act('/pick', { seat: me.pick, chip: me.chip, ready: true })
    } else if (t.id === 'unready') {
      act('/pick', { seat: me.pick, chip: me.chip, ready: false })
    } else if (t.id === 'start') {
      if (confirm(`今いる ${state.players.length}人（席も ${state.players.length}席）で始めますか？あとから参加はできません。`)) act('/start')
    } else if (t.id === 'leave') {
      if (confirm('この部屋から抜けますか？')) act('/leave', {}, () => { token = ''; store.del('seat:' + code); state = null })
    } else if (t.id === 'reset') {
      if (confirm('同じメンバーでもう一回やりますか？（今回の結果は「前回の結果」に残ります）')) act('/reset')
    } else if (t.id === 'copy') {
      navigator.clipboard.writeText(inviteUrl()).then(() => { $('copied').textContent = 'コピーしました' }, () => { $('share').select(); $('copied').textContent = 'コピーできませんでした。URLを長押ししてコピーしてください' })
    } else if (t.id === 'copy-result') {
      const text = state.players.filter((p) => p.seat !== null).sort((a, b) => a.seat - b.seat).map((p) => `${p.seat}番：${p.name}`).join('\n')
      navigator.clipboard.writeText(text).then(() => { $('copied2').textContent = 'コピーしました' }, () => { $('copied2').textContent = 'コピーできませんでした' })
    }
  })

  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); else if (code) { refresh(); poll() } })
  window.addEventListener('hashchange', boot)
  // 課題アプリのメニューから開いた時だけ「戻る」を出す（招待URLから来た人には出さない）
  try { $('back').hidden = sessionStorage.getItem('seat:from-app') !== '1' } catch { /* なし */ }
  boot()
})()
