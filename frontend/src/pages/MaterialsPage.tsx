import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type Course, type Material, type Materials, type Textbook, type UnblockedMaterial } from './../api'
import { formatFull } from './../time'

const biologyTitle = 'やさしい基礎生物学'
const biologyLessonName = /^やさしい基礎生物学 第\d+回（\d+月\d+日）$/

// 授業資料。Canvas のコースの「ファイル」を一覧にし、取り出してスマホの共有メニューに渡す。
// 共有メニューからファイルに保存したり、ほかのアプリに渡せる。
// 学校のプリンターへの、スマホからの直接の印刷は使えない（2026-10-30に確認：学校の印刷サーバーが
// PDF をそのまま受け付けず、公式アプリ Print Utility でも異常終了する。spec「授業資料」）。
export default function MaterialsPage() {
  const [courses, setCourses] = useState<Course[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .courses()
      .then((cs) => setCourses(cs.filter((c) => c.selected).sort((a, b) => Number(b.is_current) - Number(a.is_current))))
      .catch((e) => setError(e instanceof Error ? e.message : '読み込めませんでした'))
  }, [])

  return (
    <>
      <header className="top">
        <h1>授業資料</h1>
      </header>
      <p className="muted">
        Canvasの資料を取り出して、共有メニューからファイルに保存したり、ほかのアプリに渡せます。
      </p>
      <p className="muted" style={{ fontSize: 13 }}>
        学校のプリンターで印刷する時は、学校のパソコンを使ってください（スマホからの印刷は、学校の
        印刷サーバーの設定で、今は通りません）。
      </p>
      <Textbooks />
      {error && <div className="error">{error}</div>}
      {courses === null ? (
        <p className="muted">読み込み中…</p>
      ) : courses.length === 0 ? (
        <div className="card">「コース」で受講しているコースを選ぶと、ここに資料が出ます。</div>
      ) : (
        courses.map((c) => <CourseMaterials key={c.id} course={c} />)
      )}
    </>
  )
}

function Textbooks() {
  const [books, setBooks] = useState<Textbook[]>([])
  useEffect(() => {
    api.textbooks().then(setBooks).catch(() => setBooks([]))
  }, [])
  if (books.length === 0) return null
  const biologyLessons = books.filter(({ name }) => biologyLessonName.test(name))
  const firstBiologyLesson = biologyLessons[0]
  return (
    <div className="card">
      <p className="section-label">教科書</p>
      {books.map((book) => {
        if (book === firstBiologyLesson) return <BiologyLessons key={biologyTitle} lessons={biologyLessons} />
        if (biologyLessonName.test(book.name)) return null
        return <TextbookRow key={book.name} book={book} />
      })}
    </div>
  )
}

function BiologyLessons({ lessons }: { lessons: Textbook[] }) {
  const storageKey = 'kadai.materials.open.textbook.biology'
  const [open, setOpen] = useState(() => {
    try {
      return sessionStorage.getItem(storageKey) === '1'
    } catch {
      return false
    }
  })
  const ordered = [...lessons].sort((a, b) => a.name.localeCompare(b.name, 'ja', { numeric: true }))
  return (
    <details
      className="textbook-group"
      open={open}
      onToggle={(event) => {
        const isOpen = event.currentTarget.open
        setOpen(isOpen)
        try {
          sessionStorage.setItem(storageKey, isOpen ? '1' : '0')
        } catch {
          // 保存できなくても、開閉はできる。
        }
      }}
    >
      <summary>{biologyTitle}</summary>
      {ordered.map((book) => (
        <TextbookRow key={book.name} book={book} label={book.name.slice(biologyTitle.length + 1)} />
      ))}
    </details>
  )
}

function TextbookRow({ book, label = book.name }: { book: Textbook; label?: string }) {
  return (
    <div className="row" style={{ flexWrap: 'wrap', alignItems: 'center' }}>
      <span style={{ flex: 1, minWidth: 160, overflowWrap: 'anywhere' }}>
        {label}
        <span className="muted" style={{ fontSize: 12 }}> {sizeText(book.size)}</span>
      </span>
      <Link className="btn primary" to={`/materials/view/0?k=textbook&n=${encodeURIComponent(book.name)}`}>
        開く
      </Link>
    </div>
  )
}

function sizeText(size: number | null): string {
  if (size === null) return ''
  if (size < 1024 * 1024) return `${Math.max(1, Math.round(size / 1024))}KB`
  return `${(size / 1024 / 1024).toFixed(1)}MB`
}

function CourseMaterials({ course }: { course: Course }) {
  // 閲覧画面から「戻る」で帰った時に、開いていたコースがそのまま開いているように覚えておく
  const storageKey = `kadai.materials.open.${course.id}`
  const [open, setOpen] = useState(() => {
    try {
      return sessionStorage.getItem(storageKey) === '1'
    } catch {
      return false
    }
  })
  const [data, setData] = useState<Materials | null>(null)
  const [error, setError] = useState<string | null>(null)

  // 開くたびに読み直す（先生がロックを解除した資料や、新しくできた解答表示版が、アプリを開き直さなくても出る）
  useEffect(() => {
    if (!open) return
    setError(null)
    api
      .materials(course.id)
      .then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : '読み込めませんでした'))
  }, [open, course.id])

  return (
    <details
      className="card"
      open={open}
      onToggle={(e) => {
        const isOpen = (e.target as HTMLDetailsElement).open
        setOpen(isOpen)
        try {
          sessionStorage.setItem(storageKey, isOpen ? '1' : '0')
        } catch {
          // 覚えられなくても動く
        }
      }}
    >
      <summary style={{ cursor: 'pointer', fontWeight: 600 }}>
        {course.name}
        {course.is_current && <span className="badge ok" style={{ marginLeft: 6 }}>今のQ</span>}
      </summary>
      {error && <div className="error">{error}</div>}
      {open && data === null && !error && <p className="muted">読み込み中…</p>}
      {data && data.unblocked.length > 0 && (
        <div>
          <p className="section-label">解答表示版（空欄の目隠しを外した資料）</p>
          {data.unblocked.map((u) => (
            <UnblockedRow key={u.id} file={u} />
          ))}
        </div>
      )}
      {data && data.backups.length > 0 && (
        <details>
          <summary className="section-label" style={{ cursor: 'pointer' }}>
            バックアップ（先生がロックしても見られます・{data.backups.length}件）
          </summary>
          {data.backups.map((b) => (
            <MaterialRow
              key={b.id}
              file={{ id: b.id, name: b.name, size: b.size, content_type: null, updated_at: b.backed_up_at, locked: false }}
              fetcher={api.downloadBackup}
              kind="backup"
            />
          ))}
        </details>
      )}
      {data && !data.available && <p className="muted">{data.reason}</p>}
      {data && data.available && data.groups.length === 0 && data.unblocked.length === 0 && (
        <p className="muted">資料はありません。</p>
      )}
      {data?.available &&
        data.groups.map((g) => (
          <div key={g.name}>
            <p className="section-label">{g.name}</p>
            {g.files.map((f) => (
              <MaterialRow key={`${g.name}-${f.id}`} file={f} />
            ))}
          </div>
        ))}
    </details>
  )
}

// 解答表示版。サーバーに保存してあるので、取り出す手間なしにそのまま開ける。
// 「開く」はアプリの中の閲覧画面（上に「← 戻る」がある）で開く。PDF を直接開くと、
// ホーム画面のアプリ（iPhone）では戻るボタンがなくて戻れなくなる。保存・共有は閲覧画面の右上
function UnblockedRow({ file }: { file: UnblockedMaterial }) {
  return (
    <div className="row" style={{ flexWrap: 'wrap', alignItems: 'center' }}>
      <span style={{ flex: 1, minWidth: 160, overflowWrap: 'anywhere' }}>
        {file.name}
        <span className="muted" style={{ fontSize: 12 }}>
          {' '}
          {sizeText(file.size)}
          {`・${formatFull(file.updated_at)}`}
        </span>
      </span>
      <Link className="btn primary" to={`/materials/view/${file.id}?n=${encodeURIComponent(file.name)}`}>
        開く
      </Link>
    </div>
  )
}

function MaterialRow({
  file,
  fetcher = api.downloadMaterial,
  kind = 'material',
}: {
  file: Material
  fetcher?: (id: number, name: string) => Promise<File>
  kind?: 'material' | 'backup'
}) {
  const isPdf = file.name.toLowerCase().endsWith('.pdf') || (file.content_type ?? '').includes('pdf')
  const [fetched, setFetched] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // 描画のたびに作ると、使われない URL がメモリに溜まる。取り出したファイルごとに1つだけ作る
  const [objectUrl, setObjectUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!fetched) return
    const url = URL.createObjectURL(fetched)
    setObjectUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [fetched])

  async function fetchFile() {
    setBusy(true)
    setError(null)
    try {
      // バックアップがあれば、Canvas ではなくサーバーのコピーから取る（速く、ロックされていても取れる）
      setFetched(file.backup_id ? await api.downloadBackup(file.backup_id, file.name) : await fetcher(file.id, file.name))
    } catch (e) {
      setError(e instanceof Error ? e.message : '取り出せませんでした')
    } finally {
      setBusy(false)
    }
  }

  async function share() {
    if (!fetched) return
    try {
      await navigator.share({ files: [fetched] })
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') return
      setError('共有できませんでした。「保存」から保存してください。')
    }
  }

  const canShare =
    fetched !== null &&
    typeof navigator.share === 'function' &&
    (typeof navigator.canShare !== 'function' || navigator.canShare({ files: [fetched] }))

  return (
    <div className="row" style={{ flexWrap: 'wrap', alignItems: 'center' }}>
      <span style={{ flex: 1, minWidth: 160, overflowWrap: 'anywhere' }}>
        {file.name}
        <span className="muted" style={{ fontSize: 12 }}>
          {' '}
          {sizeText(file.size)}
          {file.updated_at ? `・${formatFull(file.updated_at)}` : ''}
        </span>
      </span>
      {file.locked && !file.backup_id ? (
        <span className="muted" style={{ fontSize: 13 }}>
          公開前
        </span>
      ) : fetched ? (
        <>
          {canShare && (
            <button className="primary" onClick={() => void share()}>
              共有・保存
            </button>
          )}
          {objectUrl && (
            <a href={objectUrl} download={fetched.name}>
              保存
            </a>
          )}
        </>
      ) : (
        <>
          {isPdf && (
            <Link
              className="btn primary"
              to={`/materials/view/${file.backup_id ?? file.id}?k=${file.backup_id ? 'backup' : kind}&n=${encodeURIComponent(file.name)}`}
            >
              開く
            </Link>
          )}
          <button disabled={busy} onClick={() => void fetchFile()}>
            {busy ? '取り出し中…' : '取り出す'}
          </button>
        </>
      )}
      {error && <div className="error" style={{ width: '100%' }}>{error}</div>}
    </div>
  )
}
