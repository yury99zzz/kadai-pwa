import { useCallback, useEffect, useMemo, useState } from 'react'

import { api, type AssignmentDetail } from './../api'
import { StaleAppError, photoToPdf } from './../pdf'
import {
  buildFileNames,
  isStudentNumber,
  loadStudentNumber,
  maxPhotos,
  parseSubmission,
  saveStudentNumber,
} from './../submission'

// 課題の詳細画面の「提出用PDFを作る」。写真1枚を PDF 1つにし、ルールどおりの名前を付けて共有する。
// 写真も PDF も学生番号も、この端末の中だけで扱う（サーバーには送らない）。
export default function SubmissionPdfCard({
  item,
  onSubmitted,
}: {
  item: AssignmentDetail
  onSubmitted: () => void
}) {
  const sub = useMemo(
    () => parseSubmission(item.course_name, item.title, item.type),
    [item.course_name, item.title, item.type],
  )
  const [open, setOpen] = useState(false)
  const [studentNumber, setStudentNumber] = useState(loadStudentNumber)
  const [photos, setPhotos] = useState<File[]>([])
  const [pdfs, setPdfs] = useState<File[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  // アプリから直接提出できるか。確かめ終わるまでは決めない（失敗した時に黙って共有に
  // 切り替えると、提出のつもりで共有メニュー（印刷など）が開いてしまう）
  const [mode, setMode] = useState<'checking' | 'direct' | 'share' | 'error'>('checking')
  const [submitting, setSubmitting] = useState(false)
  // 提出が終わった PDF は二度出さない（出し直す時は写真を選び直す）
  const [submitted, setSubmitted] = useState(false)

  const checkMode = useCallback(() => {
    setMode('checking')
    api
      .canvasLink()
      .then((l) => setMode((l.linked && l.status === 'ok') || l.admin_token ? 'direct' : 'share'))
      .catch(() => setMode('error'))
  }, [])

  useEffect(() => {
    if (open) checkMode()
  }, [open, checkMode])


  const previews = useMemo(() => photos.map((p) => URL.createObjectURL(p)), [photos])
  useEffect(() => () => previews.forEach((u) => URL.revokeObjectURL(u)), [previews])

  if (!sub) return null

  const limit = maxPhotos(sub)
  const validNumber = isStudentNumber(studentNumber)
  const names = validNumber && photos.length > 0 ? buildFileNames(studentNumber, sub, photos.length) : []

  function changePhotos(next: File[]) {
    setPhotos(next)
    setPdfs(null)
    setSubmitted(false)
    setNotice(null)
    setError(null)
  }

  function addPhotos(files: FileList | null) {
    if (!files || files.length === 0) return
    const picked = Array.from(files)
    changePhotos(limit === 1 ? picked.slice(0, 1) : [...photos, ...picked].slice(0, limit))
  }

  function move(i: number, d: -1 | 1) {
    const j = i + d
    if (j < 0 || j >= photos.length) return
    const next = [...photos]
    ;[next[i], next[j]] = [next[j], next[i]]
    changePhotos(next)
  }

  async function makePdfs() {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      saveStudentNumber(studentNumber)
      const out: File[] = []
      // 1枚ずつ順番に作る（iPhone は大きな画像を同時にいくつも扱えない）
      for (let i = 0; i < photos.length; i++) {
        out.push(await photoToPdf(photos[i], names[i]))
      }
      setPdfs(out)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'PDFを作れませんでした')
      if (e instanceof StaleAppError) {
        // 古い版のまま開いていた。少し待って新しい版に読み込み直す（写真は選び直しになる）
        window.setTimeout(() => window.location.reload(), 2500)
      }
    } finally {
      setBusy(false)
    }
  }

  async function share() {
    if (!pdfs) return
    setError(null)
    try {
      await navigator.share({ files: pdfs })
      setNotice(
        mode === 'share'
          ? '共有しました。Canvasのアプリで提出先の課題を選んで提出してください。'
          : 'ほかのアプリに送りました。',
      )
    } catch (e) {
      // 共有をキャンセルした時は何も出さない
      if (e instanceof DOMException && e.name === 'AbortError') return
      setError('共有できませんでした。下の「保存」から1つずつ保存してください。')
    }
  }

  async function submitToCanvas() {
    if (!pdfs) return
    // 提出は取り消せない（出し直しはできる）ので、提出先とファイルを見せてから出す
    const ok = window.confirm(
      `「${item.title}」（${item.course_name}）に、次の${pdfs.length}ファイルを提出します。\n\n` +
        pdfs.map((f) => `・${f.name}`).join('\n') +
        '\n\n提出は取り消せません（出し直しはできます）。よろしいですか？',
    )
    if (!ok) return
    setSubmitting(true)
    setError(null)
    setNotice(null)
    try {
      const r = await api.submitAssignment(item.id, pdfs)
      const at = new Date(r.submitted_at).toLocaleTimeString('ja-JP', {
        hour: '2-digit',
        minute: '2-digit',
      })
      setNotice(
        `${at}に${r.submitted_files}ファイルを提出しました。Canvasでも提出を確認できます。` +
          '出し直す時は写真を選び直してください。',
      )
      setSubmitted(true)
      onSubmitted()
    } catch (e) {
      setError(e instanceof Error ? e.message : '提出できませんでした')
    } finally {
      setSubmitting(false)
    }
  }

  const canShare =
    pdfs !== null &&
    typeof navigator.share === 'function' &&
    (typeof navigator.canShare !== 'function' || navigator.canShare({ files: pdfs }))

  if (!open) {
    return (
      <div className="card">
        <p className="muted" style={{ marginTop: 0 }}>
          写真から、提出用のPDF（{sub.kind === 'exercise' ? '1枚ごとに1ファイル' : '1ファイル'}）を
          ルールどおりの名前で作れます。
        </p>
        <button className="primary" onClick={() => setOpen(true)}>
          提出用PDFを作る
        </button>
      </div>
    )
  }

  return (
    <div className="card" id="submission-pdf">
      <p className="muted" style={{ marginTop: 0 }}>
        提出用PDF（写真1枚＝PDF1つ。写真とPDFはこの端末の中だけで作ります）
      </p>

      {error && <div className="error">{error}</div>}
      {notice && <div className="notice">{notice}</div>}

      <label className="field">
        <span>学生番号の下5桁（例：25B31203 なら 31203。この端末にだけ保存）</span>
        <input
          type="text"
          inputMode="numeric"
          maxLength={5}
          value={studentNumber}
          placeholder="31203"
          onChange={(e) => {
            const v = e.target.value.replace(/\D/g, '').slice(0, 5)
            setStudentNumber(v)
            saveStudentNumber(v)
            setPdfs(null)
          }}
        />
      </label>

      <label className="field">
        <span>
          写真を選ぶ（{limit === 1 ? '1枚' : '何枚でも。2枚以上なら1枚目から順にＮｏ．１、２…'}）
        </span>
        <input
          type="file"
          accept="image/*"
          multiple={limit > 1}
          onChange={(e) => {
            addPhotos(e.target.files)
            e.target.value = '' // 同じ写真をもう一度選べるようにする
          }}
        />
      </label>

      {photos.map((p, i) => (
        <div className="row" key={`${p.name}-${i}`} style={{ alignItems: 'center' }}>
          <img
            src={previews[i]}
            alt={`${i + 1}枚目`}
            style={{ width: 56, height: 56, objectFit: 'cover', borderRadius: 6 }}
          />
          <span style={{ flex: 1, overflowWrap: 'anywhere', fontSize: 14 }}>
            {names[i] ? `${names[i]}.pdf` : `${i + 1}枚目`}
          </span>
          {limit > 1 && (
            <>
              <button aria-label="上へ" disabled={i === 0 || busy} onClick={() => move(i, -1)}>
                ↑
              </button>
              <button
                aria-label="下へ"
                disabled={i === photos.length - 1 || busy}
                onClick={() => move(i, 1)}
              >
                ↓
              </button>
            </>
          )}
          <button
            aria-label="外す"
            disabled={busy}
            onClick={() => changePhotos(photos.filter((_, j) => j !== i))}
          >
            ✕
          </button>
        </div>
      ))}

      {!validNumber && <p className="muted">学生番号の下5桁を入れるとファイル名が決まります。</p>}

      <div className="btn-row" style={{ marginBottom: 0 }}>
        <button
          className={pdfs ? '' : 'primary'}
          disabled={busy || !validNumber || photos.length === 0}
          onClick={() => void makePdfs()}
        >
          {busy ? 'PDFを作成中…' : `① PDFを作る（${photos.length}ファイル）`}
        </button>
        {pdfs && mode === 'checking' && <button disabled>確認中…</button>}
        {pdfs && mode === 'direct' && !submitted && (
          <button
            className="primary"
            id="submit-to-canvas"
            disabled={submitting}
            onClick={() => void submitToCanvas()}
          >
            {submitting ? '提出中…' : '② Canvasに提出する'}
          </button>
        )}
        {pdfs && mode === 'share' && canShare && (
          <button className="primary" onClick={() => void share()}>
            ② Canvasのアプリで提出する（共有メニュー）
          </button>
        )}
      </div>
      {pdfs && mode === 'error' && (
        <div className="error">
          Canvasとの連携の状態を確かめられませんでした。
          <button style={{ marginLeft: 8 }} onClick={checkMode}>
            もう一度確かめる
          </button>
        </div>
      )}
      {pdfs && mode === 'share' && (
        <p className="muted" style={{ marginBottom: 0 }}>
          共有メニューで「Canvas Student」を選び、提出先の課題を選んでください。設定でCanvasと
          連携すると、このアプリから直接提出できます。
        </p>
      )}

      {pdfs && (
        <div style={{ marginTop: 10 }}>
          {/* 提出とは別の操作（印刷・保存）。提出のボタンと間違えないように分けて置く */}
          {canShare && mode !== 'share' && (
            <button style={{ marginBottom: 6 }} disabled={submitting} onClick={() => void share()}>
              ほかのアプリに送る（印刷・保存）
            </button>
          )}
          <p className="muted" style={{ margin: '0 0 4px' }}>
            {canShare ? '保存だけしたい時は：' : 'この端末では共有メニューが使えないので、1つずつ保存してください：'}
          </p>
          {pdfs.map((f) => (
            <div key={f.name}>
              <a href={URL.createObjectURL(f)} download={f.name}>
                保存：{f.name}
              </a>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
