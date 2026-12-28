import { useEffect, useRef, useState } from 'react'
import Icon from '../Icon'
import { Link, useNavigate } from 'react-router-dom'
import { api, type Textbook } from '../api'
import { commitBook, updateBook, listBooks, removeBook, resolveBook, validSpan, whole, type BookMeta, type Span } from '../books'

const biology = 'やさしい基礎生物学'
const catalogKey = 'stroke.catalog'
function catalog(): Textbook[] {
  try {
    const stored = JSON.parse(localStorage.getItem(catalogKey) ?? '[]')
    return Array.isArray(stored) ? stored : []
  }
  catch { return [] }
}

function cover(meta?: BookMeta) {
  return meta ? <img className="textbook-cover" src={meta.cover} alt="" /> :
    <span className="textbook-cover book-empty" aria-hidden>＋</span>
}

export default function BookShelf({ owner }: { owner: string }) {
  const navigate = useNavigate()
  const [books, setBooks] = useState(catalog)
  const [items, setItems] = useState<BookMeta[]>([])
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState('')
  const [selection, select] = useState(0)
  const picker = useRef<HTMLInputElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const target = useRef(0)
  const importing = useRef<AbortController>()
  const full = items.find(x => x.id === whole)
  const lessons = books.filter(x => x.lesson)
  const options = [...books, { template_id: whole, name: biology + '（1冊まとめて）' }]
  const [expanded, expand] = useState(() => {
    try { return sessionStorage.getItem('kadai.materials.open.textbook.biology') === '1' }
    catch { return false }
  })

  function reload() {
    return listBooks(owner).then(setItems).catch(() => setMessage('教科書の保存領域を利用できません。ブラウザの設定をご確認ください。'))
  }
  useEffect(() => {
    void reload()
    void api.textbooks().then(list => {
      if (!list.every(b => b.template_id)) return
      let old: Textbook[] = []
      try {
        const data = JSON.parse(localStorage.getItem('kadai.cache.textbooks') ?? '{}').data
        if (Array.isArray(data)) old = data
      } catch { /* the current catalog still works */ }
      for (const b of list) {
        const match = [...books, ...old].find(x => {
          const legacy = /^やさしい基礎生物学 第(\d+)回（\d+月\d+日）$/.exec(x.name)
          return legacy && Number(legacy[1]) === b.lesson
        })
        if (b.lesson && match && !b.name.includes('（')) b.name = match.name
      }
      setBooks(list)
      localStorage.setItem(catalogKey, JSON.stringify(list))
    }).catch(() => undefined)
    window.addEventListener('focus', reload)
    return () => {
      importing.current?.abort()
      window.removeEventListener('focus', reload)
    }
  }, [owner])

  function manage(id: number) {
    select(id)
    setMessage('')
    dialog.current?.showModal()
  }
  function pick(id: number) {
    target.current = id
    picker.current?.click()
  }
  async function add(file: File) {
    const id = target.current
    const controller = new AbortController()
    importing.current = controller
    setMessage('')
    setBusy('PDFを確認中…')
    try {
      const { inspectBook } = await import('../pdfLib')
      const info = await inspectBook(file)
      setBusy('端末に保存中…')
      const meta = { ...info, id, size: file.size, anchors: {}, ranges: {}, version: crypto.randomUUID() }
      await commitBook(owner, meta, file, controller.signal, percent => setBusy('保存中 ' + percent + '%'))
      if (id === 400) {
        void api.textbookAnswers(id, new AbortController().signal)
          .then(answers => updateBook(owner, meta, { answers })).catch(() => undefined)
      }
      await reload()
      if (id === whole) manage(whole)
      else dialog.current?.close()
      void navigator.storage?.persist?.().catch(() => false)
    } catch {
      if (controller.signal.aborted) return
      setMessage('取り込めませんでした。空き容量と、破損やパスワード保護のないPDFかをご確認ください。')
    } finally { importing.current = undefined; setBusy('') }
  }

  function row(b: Textbook) {
    const id = b.template_id
    const meta = resolveBook(items, id)?.meta
    const label = b.lesson ? b.name.slice(biology.length + 1) : b.name
    if (b.size > 0) {
      const destination = (kind: 'textbook' | 'web-textbook') =>
        '/materials/view/' + id + '?k=' + kind + '&n=' + encodeURIComponent(b.name)
      return <div className="row file-row textbook-row" key={id}>
        <Link className="file-name book-title" to={destination('web-textbook')}>
          {label}<small className="file-meta">{(b.size / 1048576).toFixed(1)}MB</small>
        </Link>
        {meta && <Link className="btn small" to={destination('textbook')}>端末版</Link>}
        <Link className="btn small" aria-label={label + 'を開く'} to={destination('web-textbook')}>開く</Link>
        <a className="btn small" href={'/api/textbooks/export?id=' + id} download={b.name + '.strokebook'}
          aria-label={label + 'をiOS用に書き出す'}>iOS用</a>
        <a className="btn small" href={api.webTextbookUrl(id, true)} download={b.name + '.pdf'}
          aria-label={label + 'をダウンロード'} title="PDFをダウンロード">
          <Icon name="download" />
        </a>
      </div>
    }
    return <button key={id} className="row file-row textbook-row book-action" disabled={!!busy}
      onContextMenu={e => { e.preventDefault(); manage(id) }}
      onClick={() => meta ? navigate('/materials/view/' + id + '?k=textbook&n=' + encodeURIComponent(b.name))
        : b.lesson && full ? manage(whole) : pick(id)}>
      {!b.lesson && cover(meta)}
      <span className="file-name">{label}<small className="file-meta">{meta ? (meta.size / 1048576).toFixed(1) + 'MB' : 'PDFを追加'}</small></span>
      <span className="btn small">{meta ? '開く' : '＋'}</span>
    </button>
  }

  const selected = items.find(x => x.id === selection)
  const status = <>{busy && <p role="status"><progress /> {busy}
    <button onClick={() => importing.current?.abort()}>中止</button></p>}{message && <p role="alert">{message}</p>}</>
  return <section>
    <h2 className="section">教科書</h2>
    <div className="card rows">
      {books.map(b => !b.lesson ? row(b) : b !== lessons[0] ? null :
        <details className="textbook-group" key="bio" open={expanded} onToggle={e => {
          expand(e.currentTarget.open)
          try { sessionStorage.setItem('kadai.materials.open.textbook.biology', e.currentTarget.open ? '1' : '0') } catch {}
        }}>
          <summary>{!lessons.some(b => b.size > 0) && cover(full ?? items.find(x => x.id > 300 && x.id < 400))}<span>{biology}</span></summary>
          {lessons.map(row)}
        </details>)}
    </div>
    {books.some(b => b.size > 0) && <p className="muted">
      「iOS用」で専用ファイルを保存し、アプリの「授業」→「ここからインポート・管理」→「iOS用ファイルを取り込む」で選択します。下向き矢印は通常のPDF保存です。
    </p>}
    <button className="small" onClick={() => manage(0)} disabled={!!busy}>ここからインポート・管理</button>
    <input hidden ref={picker} type="file" accept="application/pdf,.pdf" onChange={e => {
      const file = e.currentTarget.files?.[0]
      e.currentTarget.value = ''
      if (file) void add(file)
    }} />
    {!items.length && !books.some(b => b.size > 0) && <p className="muted">利用する権利のあるPDFを選んでください。端末内に保存され、運営サーバーには送られません。</p>}
    {status}
    <dialog className="book-dialog" ref={dialog}>
      <h3>教科書のインポート</h3>
      <p>利用する権利のあるPDFを選んでください。取り込んだPDFはこの端末だけに保存され、運営サーバーには送信されません。補助データの取得時に教材IDを送ります。ブラウザのデータ消去やログアウトで消えるため原本は保管してください。</p>
      <select value={selection} disabled={!!busy} onChange={e => select(Number(e.target.value))}>
        <option value={0} disabled>取り込み先を選択</option>
        {options.map(b => <option key={b.template_id} value={b.template_id}>{b.name}</option>)}
      </select>
      <button disabled={!!busy || !selection} onClick={() => pick(selection)}>{selected ? 'PDFを差し替える' : 'PDFを選択'}</button>
      {selected && <button disabled={!!busy} onClick={async () => {
        if (!confirm('このPDFと関連する設定を端末から削除しますか？')) return
        try { await removeBook(owner, selection); await reload(); dialog.current?.close() }
        catch { setMessage('削除できませんでした') }
      }}>削除</button>}
      {selection === whole && full && <form key={full.version} onSubmit={async e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        const ranges: Record<number, Span> = {}
        for (const { template_id: id } of lessons) {
          const span: Span = [Number(data.get('a'+id)), Number(data.get('b'+id))]
          if (!span[0] && !span[1]) continue
          if (!validSpan(span, full.pages)) return setMessage('開始・終了ページを確認してください')
          ranges[id] = span
        }
        try { await updateBook(owner, full, { ranges }); await reload(); dialog.current?.close(); expand(true) }
        catch { setMessage('保存できませんでした') }
      }}>
        <p>PDFの開始〜終了ページ（全{full.pages}ページ）。未設定は空欄。分冊を取り込んだ回は分冊を優先します。</p>
        {lessons.map(({ template_id: id, lesson }) => <div key={id}>第{lesson}回
          {['a','b'].map((key, i) => <input key={key} name={key+id} type="number" min={1} max={full.pages}
            aria-label={'第'+lesson+'回'+(i ? '終了' : '開始')} defaultValue={full.ranges[id]?.[i]} />)}
        </div>)}
        <button disabled={!!busy}>範囲を保存</button>
      </form>}
      {status}
      <button onClick={() => dialog.current?.close()}>閉じる</button>
    </dialog>
  </section>
}
