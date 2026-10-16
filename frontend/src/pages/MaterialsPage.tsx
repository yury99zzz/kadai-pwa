import { useEffect, useState } from 'react'

import { api, type Course, type Material, type Materials, type UnblockedMaterial } from './../api'
import { formatFull } from './../time'

// 授業資料。Canvas のコースの「ファイル」を一覧にし、取り出してスマホの共有メニューに渡す。
// 共有メニューから学校のプリンターの公式アプリ（Print Utility）を選べば、そのまま印刷に回せる。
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
        Canvasの資料を取り出して、共有メニューから印刷のアプリ（学校のプリンターなら「Print
        Utility」）やファイルに渡せます。
      </p>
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

function sizeText(size: number | null): string {
  if (size === null) return ''
  if (size < 1024 * 1024) return `${Math.max(1, Math.round(size / 1024))}KB`
  return `${(size / 1024 / 1024).toFixed(1)}MB`
}

function CourseMaterials({ course }: { course: Course }) {
  const [open, setOpen] = useState(false)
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
    <details className="card" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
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
// 「開く」は新しいタブで開く（ホーム画面のアプリの中で開くと、戻るボタンがなくて戻れなくなる）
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
      <a className="btn primary" href={`/api/unblocked/${file.id}`} target="_blank" rel="noopener">
        開く
      </a>
      <a className="btn" href={`/api/unblocked/${file.id}?download=1`}>
        保存
      </a>
    </div>
  )
}

function MaterialRow({ file }: { file: Material }) {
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
      setFetched(await api.downloadMaterial(file.id, file.name))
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
      {file.locked ? (
        <span className="muted" style={{ fontSize: 13 }}>
          公開前
        </span>
      ) : fetched ? (
        <>
          {canShare && (
            <button className="primary" onClick={() => void share()}>
              共有・印刷
            </button>
          )}
          {objectUrl && (
            <a href={objectUrl} download={fetched.name}>
              保存
            </a>
          )}
        </>
      ) : (
        <button disabled={busy} onClick={() => void fetchFile()}>
          {busy ? '取り出し中…' : '取り出す'}
        </button>
      )}
      {error && <div className="error" style={{ width: '100%' }}>{error}</div>}
    </div>
  )
}
