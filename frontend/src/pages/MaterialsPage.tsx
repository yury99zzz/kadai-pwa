import { useCallback, useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { Link, useLocation } from 'react-router-dom'

import { api, type Course, type LatestMaterial, type Material, type Materials, type Textbook, type UnblockedMaterial } from './../api'
import { readCache, recall, remember, writeCache } from './../cache'
import { calm } from '../calm'
import { fold } from './../fold'
import { NEW_MS } from './../lead'
import { formatFull } from './../time'
import { keepCourses, useLatest } from './../useAhead'
import { slotOrder } from '../ClassroomLines'
import Icon from '../Icon'
import { Empty, LoadError, Loading, PageHeader } from '../ui'

const biologyTitle = 'やさしい基礎生物学'
function TextbookCover({ id }: { id?: string }) {
  const [failed, setFailed] = useState<string>()
  if (!id || failed === id) return null
  return <img className="textbook-cover" src={'/api/textbooks/cover?id=' + encodeURIComponent(id)} alt="" onError={() => setFailed(id)} />
}
const biologyLessonName = /^やさしい基礎生物学 第\d+回（\d+月\d+日）$/

// 授業資料。Canvas のコースの「ファイル」を一覧にし、取り出してスマホの共有メニューに渡す。
// 共有メニューからファイルに保存したり、ほかのアプリに渡せる。
// 学校のプリンターへの、スマホからの直接の印刷は使えない（2026-10-30に確認：学校の印刷サーバーが
// PDF をそのまま受け付けず、公式アプリ Print Utility でも異常終了する。spec「授業資料」）。
export default function MaterialsPage({ allowed }: { allowed: boolean }) {
  const [courses, setCourses] = useState<Course[] | null>(() => recall('courses'))
  const files = useLatest()
  const latest: Record<number, LatestMaterial> = Object.fromEntries((files ?? []).map((x) => [x.course_id, x]))
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    setError(null)
    api
      .courses()
      .then((cs) => {
        setCourses(keepCourses(cs))
      })
      .catch((e) => setError(e instanceof Error ? e.message : '読み込めませんでした'))
  }, [])
  useEffect(load, [load])
  // 資料の画面の部品を先に読んでおく（最初の1つを押した時に、動きが止まらないように）
  useEffect(() => {
    const t = window.setTimeout(() => void calm().then(() => import('./PdfViewerPage')).catch(() => undefined), 1200)
    return () => window.clearTimeout(t)
  }, [])

  // 今のQの授業を、週のはじめの時限から並べる（場所が毎日変わらないように）
  const now = (courses?.filter((c) => !c.is_past) ?? []).sort((a, b) => slotOrder(a.timetable) - slotOrder(b.timetable))
  const past = courses?.filter((c) => c.is_past) ?? []

  return (
    <>
      {/* 下のタブ「授業」の最初の画面。教科書、今の授業の資料の順に出し、たまに使うシラバスは下に */}
      <PageHeader title="授業" />
      {allowed ? <Textbooks /> : <section><h2 className="section">教科書</h2><p className="muted">教科書は、運営者が許可した人だけが見られます</p></section>}
      {error ? (
        <LoadError message={error} onRetry={load} />
      ) : courses === null ? (
        <Loading />
      ) : courses.length === 0 ? (
        <Empty icon="materials">
          受講しているコースをまだ取れていません。少し待ってから開き直してください。
        </Empty>
      ) : (
        <>
          <h2 className="section">今のQの授業</h2>
          {now.length > 0 && (
            <ul className="card list">
              {now.map((c) => (
                <CourseMaterials key={c.id} course={c} latest={latest[c.id]} />
              ))}
            </ul>
          )}
          {now.length === 0 && <p className="muted">今のQの授業はありません。</p>}
        </>
      )}
      {past.length > 0 && (
        <details className="fold">
          <summary>終わったQ・前年度の資料（{past.length}件）</summary>
          <ul className="card list">
            {past.map((c) => (
              <CourseMaterials key={c.id} course={c} latest={latest[c.id]} />
            ))}
          </ul>
        </details>
      )}
      <nav className="card menu" aria-label="授業の情報">
        <Link to="/syllabus" className="menu-row">
          <Icon name="syllabus" size={20} />
          <span className="menu-text">
            <b>シラバス</b>
            <small>授業を検索して内容・評価方法を見る</small>
          </span>
          <Icon name="chevronRight" className="chev" />
        </Link>
      </nav>
      <p className="muted cal-foot">
        学校のプリンターで印刷する時は、学校のパソコンを使ってください（スマホからは印刷できません）。
      </p>
    </>
  )
}

function Textbooks() {
  const [books, setBooks] = useState<Textbook[]>(() => readCache('textbooks') ?? [])
  useEffect(() => {
    api
      .textbooks()
      .then((b) => {
        writeCache('textbooks', b)
        setBooks(b)
      })
      .catch(() => undefined)
  }, [])
  if (books.length === 0) return null
  const biologyLessons = books.filter(({ name }) => biologyLessonName.test(name))
  const firstBiologyLesson = biologyLessons[0]
  return (
    <section>
      <h2 className="section">教科書</h2>
      <div className="card rows">
        {books.map((book) => {
          if (book === firstBiologyLesson) return <BiologyLessons key={biologyTitle} lessons={biologyLessons} />
          if (biologyLessonName.test(book.name)) return null
          return <TextbookRow key={book.name} book={book} />
        })}
      </div>
    </section>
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
      <summary><TextbookCover id={lessons[0]?.cover_id} /><span>{biologyTitle}</span></summary>
      {ordered.map((book) => (
        <TextbookRow key={book.name} book={book} label={book.name.slice(biologyTitle.length + 1)} />
      ))}
    </details>
  )
}

function TextbookRow({ book, label = book.name }: { book: Textbook; label?: string }) {
  return (
    <div className="row file-row textbook-row">
      {label === book.name && <TextbookCover id={book.cover_id} />}
      <span className="file-name">
        {label}
        <small className="file-meta"> {sizeText(book.size)}</small>
      </span>
      <Link className="btn small" aria-label={`${label}を開く`} to={`/materials/view/0?k=textbook&n=${encodeURIComponent(book.name)}`}>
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

function CourseMaterials({ course, latest }: { course: Course; latest?: LatestMaterial }) {
  // 閲覧画面から「戻る」で帰った時に、開いていたコースがそのまま開いているように覚えておく
  const storageKey = `kadai.materials.open.${course.id}`
  const [open, setOpen] = useState(() => {
    try {
      return sessionStorage.getItem(storageKey) === '1'
    } catch {
      return false
    }
  })
  const box = useRef<HTMLDetailsElement>(null)
  const { hash } = useLocation()
  useEffect(() => {
    if (hash !== `#course-${course.id}` || !box.current) return
    const group = box.current.closest('details.fold')
    group?.setAttribute('open', '')
    setOpen(true)
    const frame = requestAnimationFrame(() => box.current?.scrollIntoView({ block: 'center' }))
    return () => cancelAnimationFrame(frame)
  }, [hash, course.id])
  const [data, setData] = useState<Materials | null>(() => recall(`materials.${course.id}`))
  const [error, setError] = useState<string | null>(null)

  // 開くたびに読み直す（先生がロックを解除した資料や、新しくできた解答表示版が、アプリを開き直さなくても出る）
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!open) return
    setError(null)
    api
      .materials(course.id)
      .then((d) => {
        const first = !recall(`materials.${course.id}`)
        remember(`materials.${course.id}`, d)
        // 初めて届いた時は「読み込み中」から中身へ、開く動きの続きとして広げる
        if (first && box.current) fold(box.current, () => flushSync(() => setData(d)))
        else setData(d)
      })
      .catch((e) => setError(e instanceof Error ? e.message : '読み込めませんでした'))
  }, [open, course.id, attempt])

  const body = (
    <div className="course-body">
      {error && <LoadError message={error} onRetry={() => setAttempt((n) => n + 1)} />}
      {open && data === null && !error && <Loading />}
      {data && data.unblocked.length > 0 && (
        <div>
          <p className="section-label">解答表示版（目隠しを外した資料）</p>
          {data.unblocked.map((u) => (
            <UnblockedRow key={u.id} file={u} />
          ))}
        </div>
      )}
      {data && data.backups.length > 0 && (
        <details>
          <summary className="section-label">
            バックアップ（{data.backups.length}件。先生がロックしても見られます）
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
    </div>
  )
  const newest = latest && (
    <Link className="course-latest" to={`/materials/view/${latest.id}?k=backup&n=${encodeURIComponent(latest.name)}`}>
      <span className="one-line">
        最新の資料：<span data-title>{latest.name}</span>
      </span>
      {Date.now() - Date.parse(latest.backed_up_at) < NEW_MS && <span className="badge">新着</span>}
      <Icon name="chevronRight" className="chev" />
    </Link>
  )
  return (
    <li className="course">
      <details
        ref={box}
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
        <summary>
          <span className="course-name">{course.name}</span>
          <span className="course-open">資料一覧</span>
        </summary>
        {body}
      </details>
      {newest}
    </li>
  )
}

// 解答表示版。サーバーに保存してあるので、取り出す手間なしにそのまま開ける。
// 「開く」はアプリの中の閲覧画面（上に「← 戻る」がある）で開く。PDF を直接開くと、
// ホーム画面のアプリ（iPhone）では戻るボタンがなくて戻れなくなる。保存・共有は閲覧画面の右上
function UnblockedRow({ file }: { file: UnblockedMaterial }) {
  return (
    <div className="row file-row">
      <span className="file-name">
        <span data-title>{file.name}</span>
        <small className="file-meta">
          {' '}
          {sizeText(file.size)}
          {` ${formatFull(file.updated_at)}`}
        </small>
      </span>
      <Link className="btn small" aria-label={`${file.name}を開く`} to={`/materials/view/${file.id}?n=${encodeURIComponent(file.name)}`}>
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
    <div className="row file-row">
      <span className="file-name">
        <span data-title>{file.name}</span>
        <small className="file-meta">
          {' '}
          {sizeText(file.size)}
          {file.updated_at ? ` ${formatFull(file.updated_at)}` : ''}
        </small>
      </span>
      {file.locked && !file.backup_id ? (
        <span className="badge">公開前</span>
      ) : fetched ? (
        <>
          {canShare && (
            <button className="primary small" onClick={() => void share()}>
              共有・保存
            </button>
          )}
          {objectUrl && (
            <a className="btn small" href={objectUrl} download={fetched.name}>
              <Icon name="download" />
              保存
            </a>
          )}
        </>
      ) : (
        <>
          {isPdf && (
            <Link
              className="btn small"
              aria-label={`${file.name}を開く`}
              to={`/materials/view/${file.backup_id ?? file.id}?k=${file.backup_id ? 'backup' : kind}&n=${encodeURIComponent(file.name)}`}
            >
              開く
            </Link>
          )}
          {/* PDF は「開く」が主なので、取り出す（共有・保存する）ほうはアイコンだけにして1行に収める */}
          <button
            className={isPdf ? 'small icon-only' : 'small'}
            disabled={busy}
            aria-label={`${file.name}を取り出す`}
            title="取り出す（共有・保存）"
            aria-busy={busy}
            onClick={() => void fetchFile()}
          >
            <Icon name={busy ? 'refresh' : 'download'} />
            {!isPdf && (busy ? '取り出し中…' : '取り出す')}
          </button>
        </>
      )}
      {error && <div className="error file-error">{error}</div>}
    </div>
  )
}
