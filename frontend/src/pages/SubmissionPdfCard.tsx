import { useCallback, useEffect, useMemo, useState } from 'react'

import { api, type AssignmentDetail, type ScheduleState } from './../api'
import { StaleAppError, photoToPdf } from './../pdf'
import {
  MAX_TOTAL_BYTES,
  buildFileNames,
  isPdf,
  isStudentNumber,
  loadStudentNumber,
  maxPhotos,
  parseSubmission,
  plainFileNames,
  saveStudentNumber,
} from './../submission'
import Icon from '../Icon'
import { CardTitle } from '../ui'
import { formatFull } from './../time'

// Canvas に提出できるか。direct＝このアプリから直接出せる / share＝連携していないので共有で渡す /
// error＝連携の状態を確かめられなかった
export type SubmitMode = 'checking' | 'direct' | 'share' | 'error'

// 課題の詳細画面の「提出」。PDF か写真を選んで、確認してから Canvas に提出する。
// 構造力学の課題は、先生のルールどおりのファイル名を付ける。それ以外は選んだファイルの名前のまま出す。
// 写真は端末の中で1枚ずつ PDF にする。学生番号は端末の中にだけ置く。
export default function SubmissionPdfCard({
  item,
  mode,
  onRetryMode,
  onSubmitted,
}: {
  item: AssignmentDetail
  mode: SubmitMode
  onRetryMode: () => void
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
  const [submitting, setSubmitting] = useState(false)
  // 提出が終わった PDF は二度出さない（出し直す時は写真を選び直す）
  const [submitted, setSubmitted] = useState(false)
  // 予約提出（解放されたら自動で提出する）。公開時刻が未来の課題だけで使う
  const [schedule, setSchedule] = useState<ScheduleState | null>(null)
  const [scheduling, setScheduling] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const locked = item.unlock_at !== null && new Date(item.unlock_at).getTime() > Date.now()

  const loadSchedule = useCallback(() => {
    if (item.unlock_at === null) return
    api
      .getSchedule(item.id)
      .then(setSchedule)
      .catch(() => undefined) // 見られなくても、普段の提出は使える
  }, [item.id, item.unlock_at])

  // 予約の状態を読む。アプリに戻ってきた時も読み直す（公開されて、自動提出が済んだかを見るため）
  useEffect(() => {
    loadSchedule()
    const onVisible = () => {
      if (document.visibilityState === 'visible') loadSchedule()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [loadSchedule])

  const previews = useMemo(() => photos.map((p) => URL.createObjectURL(p)), [photos])
  useEffect(() => () => previews.forEach((u) => URL.revokeObjectURL(u)), [previews])

  // 「保存」のリンク先。描画のたびに作ると、使われない URL がメモリに溜まる（PDF は大きい）。
  // 作った PDF ごとに1回だけ作り、作り直した時・画面を離れた時に返す
  const pdfUrls = useMemo(() => (pdfs ?? []).map((f) => URL.createObjectURL(f)), [pdfs])
  useEffect(() => () => pdfUrls.forEach((u) => URL.revokeObjectURL(u)), [pdfUrls])

  // 決まった名前がない課題は、アプリから直接出せる時だけ（出せない時は、下の「Canvas で開く」から出す）
  if (!sub && !(item.accepts_upload && mode === 'direct')) return null

  const limit = maxPhotos(sub)
  const validNumber = !sub || isStudentNumber(studentNumber)
  const names =
    photos.length === 0 || !validNumber ? [] : sub ? buildFileNames(studentNumber, sub, photos.length) : plainFileNames(photos)
  const tooBig = pdfs !== null && pdfs.reduce((n, f) => n + f.size, 0) > MAX_TOTAL_BYTES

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
      if (sub) saveStudentNumber(studentNumber)
      const out: File[] = []
      // 1枚ずつ順番に作る（iPhone は大きな画像を同時にいくつも扱えない）
      for (let i = 0; i < photos.length; i++) {
        out.push(
          isPdf(photos[i])
            ? new File([photos[i]], `${names[i]}.pdf`, { type: 'application/pdf' })
            : await photoToPdf(photos[i], names[i]),
        )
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
          '出し直す時はファイルを選び直してください。',
      )
      setSubmitted(true)
      // 出し終わったファイルは片付ける（もう一度押して二重に出さないように）
      setPhotos([])
      setPdfs(null)
      onSubmitted()
    } catch (e) {
      setError(e instanceof Error ? e.message : '提出できませんでした')
    } finally {
      setSubmitting(false)
    }
  }

  async function createSchedule() {
    if (!pdfs || !item.unlock_at) return
    setScheduling(true)
    setError(null)
    setNotice(null)
    try {
      setSchedule(await api.createSchedule(item.id, pdfs))
      setConfirmed(false)
      setNotice('予約しました。公開されたら自動で提出して、結果を通知でお知らせします。')
    } catch (e) {
      setError(e instanceof Error ? e.message : '予約できませんでした')
    } finally {
      setScheduling(false)
    }
  }

  async function cancelSchedule() {
    if (!window.confirm('予約を取り消します。預かったPDFはすぐに削除されます。よろしいですか？')) return
    setScheduling(true)
    setError(null)
    try {
      setSchedule(await api.cancelSchedule(item.id))
      setNotice('予約を取り消しました。')
    } catch (e) {
      setError(e instanceof Error ? e.message : '取り消せませんでした')
      loadSchedule()
    } finally {
      setScheduling(false)
    }
  }

  async function clearSchedule() {
    try {
      setSchedule(await api.cancelSchedule(item.id))
    } catch {
      // 消せなくても、次に読み直した時にまた出るだけ
    }
  }

  const direct = mode === 'direct'
  const scheduleActive = schedule !== null && (schedule.status === 'pending' || schedule.status === 'submitting')
  const scheduleBox = schedule && schedule.status !== 'none' && schedule.status !== 'cancelled' && (
    <div className={schedule.status === 'failed' ? 'error' : 'notice'} id="schedule-box">
      {schedule.status === 'pending' && (
        <>
          予約中：{formatFull(schedule.submit_at)} ごろに自動で提出します（{schedule.file_names.join('、')}）。
          <button className="small inline-btn" disabled={scheduling} onClick={() => void cancelSchedule()}>
            取り消す
          </button>
          {schedule.attempts > 0 && <div className="muted">公開直後で混んでいるため、もう一度試しています。</div>}
        </>
      )}
      {schedule.status === 'submitting' && <>いま自動で提出しています。少ししてから、もう一度開いてください。</>}
      {schedule.status === 'done' && (
        <>
          自動で提出しました（{formatFull(schedule.finished_at)}）。Canvasでも確認してください。
          <button className="small inline-btn" onClick={() => void clearSchedule()}>
            この表示を消す
          </button>
        </>
      )}
      {schedule.status === 'failed' && (
        <>
          自動で提出できませんでした。Canvasで提出してください。
          <button className="small inline-btn" onClick={() => void clearSchedule()}>
            この表示を消す
          </button>
        </>
      )}
    </div>
  )

  const canShare =
    pdfs !== null &&
    typeof navigator.share === 'function' &&
    (typeof navigator.canShare !== 'function' || navigator.canShare({ files: pdfs }))

  if (!open) {
    return (
      <div className="card">
        <CardTitle icon="materials">提出</CardTitle>
        <p className="muted">
          {sub
            ? `PDFか写真を選ぶと、ルールどおりの名前（${sub.kind === 'exercise' ? '1枚ごとに1ファイル' : '1ファイル'}）にします。`
            : 'PDFか写真を選んで、ここからCanvasに提出できます。'}
        </p>
        {scheduleBox}
        <button className={direct && !item.done && !scheduleActive ? 'primary' : ''} onClick={() => setOpen(true)}>
          <Icon name="plus" />
          {mode === 'share' ? '提出用PDFを作る' : locked ? '公開されたら提出する' : item.done ? 'もう一度提出する' : '提出する'}
        </button>
      </div>
    )
  }

  return (
    <div className="card" id="submission-pdf">
      <CardTitle icon="materials">{direct ? '提出' : '提出用PDF'}</CardTitle>
      <p className="muted">写真は1枚ずつPDFにします。提出のボタンを押すまで、どこにも送りません。</p>

      {error && <div className="error">{error}</div>}
      {notice && <div className="notice">{notice}</div>}
      {scheduleBox}

      {sub && (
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
      )}

      <label className="field">
        <span>
          PDFか写真を選ぶ（{limit === 1 ? '1つ' : sub ? '何枚でも。2枚以上なら1枚目から順にＮｏ．１、２…' : 'いくつでも'}）
        </span>
        <input
          type="file"
          accept="application/pdf,.pdf,image/*"
          multiple={limit > 1}
          onChange={(e) => {
            addPhotos(e.target.files)
            e.target.value = '' // 同じ写真をもう一度選べるようにする
          }}
        />
      </label>

      {photos.map((p, i) => (
        <div className="row" key={`${p.name}-${i}`} style={{ alignItems: 'center' }}>
          {isPdf(p) ? (
            <span className="file-thumb">PDF</span>
          ) : (
            <img src={previews[i]} alt={`${i + 1}枚目`} className="file-thumb" />
          )}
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
          {busy ? 'PDFを用意中…' : `① 提出するファイルを用意する（${photos.length}つ）`}
        </button>
        {pdfs && mode === 'checking' && <button disabled>確認中…</button>}
        {pdfs && mode === 'direct' && !submitted && !locked && (
          <button
            className="primary"
            id="submit-to-canvas"
            disabled={submitting || tooBig}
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
      {tooBig && <div className="error">合計が20MBを超えています。写真やPDFを減らすか、Canvasで提出してください。</div>}
      {/* ロック中の課題：今は出せないので、公開されたら自動で出す予約にする。出す内容を必ず見せて確認する */}
      {pdfs && mode === 'direct' && locked && !scheduleActive && (
        <div id="schedule-form" style={{ marginTop: 10 }}>
          <p style={{ margin: '0 0 6px' }}>
            この課題はまだ公開されていません（{formatFull(item.unlock_at)} に公開）。
            公開されたら、下の内容を自動で提出できます。
          </p>
          {photos.map((p, i) => (
            <div key={`${p.name}-${i}-preview`} style={{ marginBottom: 8 }}>
              <div className="muted" style={{ fontSize: 13 }}>
                {names[i]}.pdf
              </div>
              {isPdf(p) ? (
                pdfs[i] && (
                  <a href={pdfUrls[i]} target="_blank" rel="noreferrer">
                    PDFの中身を確認する
                  </a>
                )
              ) : (
                <img
                  src={previews[i]}
                  alt={`${i + 1}枚目の内容`}
                  style={{ width: '100%', maxWidth: 360, borderRadius: 6 }}
                />
              )}
            </div>
          ))}
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', margin: '8px 0' }}>
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            <span>
              この内容を、{formatFull(item.unlock_at)} の公開と同時に自動で提出します。
              自動なので、あとから内容は確認できません。
            </span>
          </label>
          <button
            className="primary"
            id="create-schedule"
            disabled={scheduling || !confirmed || tooBig}
            onClick={() => void createSchedule()}
          >
            {scheduling ? '予約中…' : '② 解放されたら自動で提出する'}
          </button>
        </div>
      )}
      {pdfs && mode === 'share' && locked && (
        <p className="muted">自動で提出するには、「メニュー → Canvas連携」で連携してください。</p>
      )}
      {pdfs && mode === 'error' && (
        <div className="error">
          Canvasとの連携の状態を確かめられませんでした。
          <button className="small inline-btn" onClick={onRetryMode}>
            もう一度確かめる
          </button>
        </div>
      )}
      {pdfs && mode === 'share' && (
        <p className="muted" style={{ marginBottom: 0 }}>
          共有メニューで「Canvas Student」を選び、提出先の課題を選んでください。「メニュー → Canvas連携」で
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
          {pdfs.map((f, i) => (
            <div key={f.name}>
              <a href={pdfUrls[i]} download={f.name}>
                保存：{f.name}
              </a>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
