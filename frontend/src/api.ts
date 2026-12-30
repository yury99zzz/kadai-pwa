// バックエンドの API を呼ぶ。認証は HttpOnly の Cookie なので credentials: 'include'。
import { calm } from './calm'
import type { SharedAnswers } from './quiz/sharedAnswers'
import type { ResponseDetail, ResponseSummary } from './quiz/memberResponses'
import type { PatchNote } from './patchNotes'

export type Me = {
  id: number
  display_name: string
  is_admin: boolean
  textbook_allowed?: boolean
  notify_24h: boolean
  notify_3h: boolean
  notify_1h: boolean
  notify_new: boolean
  notify_feedback: boolean
  notify_patch: boolean
  notify_calendar: boolean
  quiz_auto_submit?: boolean
  quiz_auto_available?: boolean
  // 自分の小テストの回答を「みんなの回答」に出すか。available は機能が使えるサーバーか
  quiz_share_answers?: boolean
  quiz_share_available?: boolean
  quiz_data_consent?: boolean
  quiz_consent_available?: boolean
  quiz_consent_required?: boolean
  quiz_consent_version?: number
  quiet_start: number
  quiet_end: number
  course_count: number
  push_count: number
  // true の間は、Canvas と連携する画面だけを出す
  canvas_required?: boolean
}

export type AdminViewLog = { id: number; target_name: string; kind: string; created_at: string }

export type DeviceSession = {
  id: number
  device: string
  created_at: string
  last_seen_at: string | null
  is_current: boolean
}

export type Course = {
  id: number
  name: string
  selected: boolean
  // 「2026年度 3Q」など。学科の連絡用などは null
  term_label: string | null
  is_current: boolean
  is_past: boolean
  // 学部時間割から引いた曜日時限と教室（講義コードで照合）。見つからなければ空
  timetable: CourseSlot[]
  // シラバスを開くための年度と講義コード（時間割に見つかったときだけ）
  syllabus_year: number | null
  syllabus_code: string | null
}

export type CourseSlot = {
  slot: string
  rooms: string
  // 教室が 1 つに決まるか。false は複数の候補（班などで分かれる）か未定
  certain: boolean
}

export type WeekCell = {
  course_id: number
  name: string
  rooms: string
  certain: boolean
  teachers: string
  year: number | null
  code: string | null
  // 大学ポータルの教室変更で、次の授業の教室が変わっている
  room_changed: boolean
  // これからの休講・補講・教室変更の注記
  notes: string[]
}

export type WeekTimetable = {
  year: number | null
  quarter: number
  current_quarter: number | null
  weekdays: string[]
  periods: { no: number; start: string; end: string }[]
  // cells[曜日の index][時限 - 1]。空のマスは []
  cells: WeekCell[][][]
  unscheduled: { course_id: number; name: string; period_text: string; rooms: string }[]
  missing_count: number
}

export type CalendarClass = {
  course_id: number
  name: string
  period_no: number
  start: string
  end: string
  rooms: string
  certain: boolean
  year: number | null
  code: string | null
  lesson: string | null
  // 大学ポータルの掲示：休講・補講
  status: 'normal' | 'cancelled' | 'makeup'
  room_changed: boolean
  note: string | null
  // シラバスの授業計画で試験らしい回（例：「第7回 中間試験」）。目安。確定した回には出ない
  exam_hint?: string | null
  // 目安の回と、確定する時の予定の種類
  exam_lesson?: number | null
  exam_tag?: 'midterm' | 'final' | null
  // 「試験はない」として消された目安（日の詳細で元に戻せる）
  exam_dismissed?: boolean
}

export type EventKind = 'personal' | 'members' | 'course'
export type EventTag = 'midterm' | 'final' | 'cancel' | 'other'

export type Person = { id: number; display_name: string }

// カレンダーの手入力の予定
export type CalendarEvent = {
  id: number
  kind: EventKind
  title: string
  day: string
  start_time: string | null
  end_time: string | null
  place: string
  memo: string
  mine: boolean
  // メンバーの予定だけ：作った人と、選ばれた人
  creator_name: string | null
  members: Person[]
  course_id: number | null
  course_name: string | null
  tag: EventTag | null
  period_no: number | null
  // シラバスの試験の目安から確定した時、その目安の回
  exam_lesson?: number | null
}

export type EventInput = {
  kind: EventKind
  title: string
  day: string
  start_time: string | null
  end_time: string | null
  place: string
  memo: string
  member_ids: number[]
  course_id: number | null
  tag: EventTag | null
  period_no: number | null
  exam_lesson?: number | null
}

export type CalendarDeadline = {
  id: string
  title: string
  course_name: string
  type: string
  due_at: string
  done: boolean
}

export type CalendarDay = {
  date: string
  weekday: number
  holiday: string | null
  // class: 授業あり / no_class: 授業期間中だけど授業なし / off: 授業期間外・土日
  status: 'class' | 'no_class' | 'off'
  label: string | null
  quarter: number | null
  events: string[]
  classes: CalendarClass[]
  deadlines: CalendarDeadline[]
  items?: CalendarEvent[]
}

export type ClassNotice = {
  id: number
  kind: 'cancel' | 'makeup' | 'change'
  kind_label: string
  course_id: number
  course_name: string
  text: string
  when: string
  slot_text: string
  date_from: string | null
  date_to: string | null
  new_rooms: string
  rooms_before: string
  reason: string
  remark: string
  posted_at: string | null
}

export type PortalMessage = {
  id: number
  title: string
  sender: string
  received_at: string | null
  has_attachments: boolean
  // 運用者だけに返る
  visible?: boolean | null
  visibility?: 'auto' | 'show' | 'hide' | null
  recipients_students?: number | null
  detail_ok?: boolean | null
}

export type PortalMessageDetail = PortalMessage & {
  body: string
  urls: string[]
  attachments: { index: number; name: string; filename: string | null; size: number | null; available: boolean }[]
  posted_to: string | null
}

export type PortalStatus = {
  enabled: boolean
  running: boolean
  sync_times: string[]
  last_ok_at: string | null
  last_check_at: string | null
  last_error: string | null
  last_error_at: string | null
  auth_invalid: boolean
  next_retry_at: string | null
  summary: Record<string, number | string[]> | null
  notices_active: number
  messages_total: number
  messages_visible: number
}

export type AcademicDay = {
  id: number
  start_date: string
  end_date: string
  kind: 'no_class' | 'class' | 'event'
  title: string
  as_weekday: number | null
}

export type SyllabusItem = {
  year: number
  code: string
  name: string
  name_en: string
  teachers: string
  dept: string
  grade: string
  credits: string
  term_text: string
  slots_text: string
  // 検索語の前後の抜粋。ヒットした語は【】で囲まれる
  snippet: string
}

export type SyllabusSearch = { total: number; items: SyllabusItem[] }

export type SyllabusDetail = SyllabusItem & {
  purpose: string
  position: string
  goals: string
  grading: string
  notes: string
  plan: { no: string; teacher: string; body: string }[]
  textbooks: Record<string, string>[]
  references: Record<string, string>[]
  contact: string
  extra: Record<string, string>
  classrooms: CourseSlot[]
}

export type SyllabusFilters = { depts: string[]; grades: string[]; count: number }

export type SyllabusQuery = {
  q?: string
  quarter?: number
  weekday?: string
  period?: number
  grade?: string
  dept?: string
  offset?: number
}

export type Assignment = {
  id: string
  course_id: number
  course_name: string
  type: string
  title: string
  due_at: string | null
  unlock_at: string | null
  html_url: string | null
  form_urls: string[]
  done: boolean
  // Canvas の提出状況から自動で付いた提出済み
  done_by_canvas: boolean
  // 手で提出済みにしたのに Canvas では未提出のまま（出したつもり）
  canvas_unsubmitted: boolean
  muted: boolean
  // 終わったQ・前年度以前のコースの課題（画面で折りたたむ）
  is_past: boolean
  // 小テストの種類。new（New Quizzes）/ classic（クラシッククイズ）。小テストでなければ、またはまだ分からなければ null
  quiz_kind: 'new' | 'classic' | null
}

// 小テストの受験前の条件（読み取りだけ。受験は始めない）
export type QuizAttempts = {
  unlimited: boolean
  max: number | null
  completed: number | null
  remaining: number | null
  cooling_seconds: number | null
}

export type QuizInfo = {
  kind: 'new' | 'classic'
  available: boolean
  // 読めなかった理由。locked=ロック中・期間外で起動できない / unavailable=読めなかった / no_token=連携がない
  reason: 'locked' | 'unavailable' | 'no_token' | null
  unlock_at: string | null
  lock_at: string | null
  due_at: string | null
  status: string | null
  quiz_type: string | null
  points_possible: number | null
  question_count: number | null
  attempts: QuizAttempts | null
  time_limit_seconds: number | null
  allow_backtracking: boolean | null
  one_at_a_time: boolean | null
  access_code_required: boolean | null
  // IP 制限の有無だけ（許可されているかは、サーバーから見た値で本人の端末とは別なので出さない）
  ip_restricted: boolean | null
  multiple_session_detection: boolean | null
  // アプリ内で受けられるか（機能が有効で、対象の設定の時だけ true）。受けられない理由は in_app_reason
  in_app?: boolean
  in_app_reason?: string | null
}

// アプリ内で受けるための起動情報（トークンを含む。保存しない）
export type QuizLaunch = {
  lti_origin: string
  access_token: string
  account_uuid: string
  participant_session_id: string
}

export type AssignmentDetail = Assignment & {
  quiz_version?: number
  canvas_updated_at?: string | null
  description: string | null
  // ファイルのアップロードで提出する課題か（アプリから PDF を提出できるか）。まだ分からなければ null
  accepts_upload: boolean | null
}

// 授業資料（Canvas のコースのファイル）
export type Material = {
  id: number
  name: string
  size: number | null
  content_type: string | null
  updated_at: string | null
  locked: boolean
  // サーバーにバックアップがあればその ID（Canvas を通さず速く開ける。ロックされても開ける）
  backup_id?: number | null
}

// 先生の目隠しを外した版（解答表示版）。Canvas と連携していなくても、コースを選んでいれば見られる
export type UnblockedMaterial = {
  id: number
  name: string
  size: number | null
  updated_at: string
}

// サーバーにバックアップした授業資料（先生がロックしても見られる）
export type BackupMaterial = {
  id: number
  name: string
  size: number
  backed_up_at: string
}

// 教科書（運用者だけが見られる自分用の PDF）
export type Textbook = {
  name: string
  size: number
  cover_id?: string
}

export type TextbookAnswers = Record<string, Record<string, string[]>>

// コースごとの、いちばん新しく保存した資料
export type LatestMaterial = { course_id: number; id: number; name: string; backed_up_at: string }

export type Materials = {
  available: boolean
  reason: string | null
  unblocked: UnblockedMaterial[]
  backups: BackupMaterial[]
  // モジュール（講義ごと、新しい順）と、モジュールにない「その他のファイル」
  groups: { name: string; files: Material[] }[]
}

// 資料を1つ取り出して File にする（共有メニューに渡すため）
async function downloadMaterial(id: number, name: string, signal?: AbortSignal): Promise<File> {
  return downloadFile(`/api/materials/${id}`, name, signal)
}

// 解答表示版（サーバーに保存してある PDF）を File にする
async function downloadUnblocked(id: number, name: string): Promise<File> {
  return downloadFile(`/api/unblocked/${id}`, name)
}

// バックアップした資料（サーバーに保存してある）を File にする
async function downloadBackup(id: number, name: string, signal?: AbortSignal): Promise<File> {
  return downloadFile(`/api/backups/${id}`, name, signal)
}

// スライド（パワーポイント）を PDF にしたもの。サーバーで変換する（初回は数十秒かかることがある）
// 初めて開く資料は、サーバーでの変換に時間がかかる。変換中は 202 が返るので、できるまで聞き直す
async function downloadSlides(id: number, name: string, signal: AbortSignal, onConverting: () => void): Promise<File> {
  const limit = Date.now() + 8 * 60_000
  let dropped = 0
  while (true) {
    try {
      const res = await send(`/api/materials/${id}/slides`, { credentials: 'include', signal })
      if (res.status !== 202) return await toFile(res, name.replace(/\.[^.]+$/, '') + '.pdf')
      onConverting()
    } catch (e) {
      // 待っている間に通信が切れても（画面を消した時など）、変換は続いているので聞き直す
      if (!(e instanceof ApiError) || e.status !== 0 || ++dropped > 3) throw e
    }
    if (Date.now() > limit) throw new ApiError(0, '変換に時間がかかっています。しばらくしてから、もう一度お試しください。')
    await new Promise((r) => window.setTimeout(r, 1000))
    signal.throwIfAborted()
  }
}

function textbookUrl(name: string): string {
  return `/api/textbooks/file?name=${encodeURIComponent(name)}`
}

const OFFLINE_MESSAGE = '通信できませんでした。電波の状態を確かめて、もう一度お試しください。'

// 圏外・サーバーに届かない時、ブラウザは英語の「Failed to fetch」を投げる。日本語の理由に直す
async function send(url: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init)
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, OFFLINE_MESSAGE)
  }
}

async function downloadFile(url: string, name: string, signal?: AbortSignal): Promise<File> {
  return toFile(await send(url, { credentials: 'include', signal }), name)
}

async function toFile(res: Response, name: string): Promise<File> {
  if (!res.ok) {
    notifyUnauthorized(res.status)
    let detail = `取り出せませんでした（${res.status}）`
    try {
      const body = await res.json()
      if (typeof body?.detail === 'string') detail = body.detail
    } catch {
      // JSON でないときはそのまま
    }
    throw new ApiError(res.status, detail)
  }
  const blob = await res.blob().catch((e: unknown) => {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, OFFLINE_MESSAGE)
  })
  // モジュールの項目名は拡張子がないことがあるので、サーバーが付けた本当のファイル名を使う
  const cd = res.headers.get('Content-Disposition') ?? ''
  const m = /filename\*=UTF-8''([^;]+)/i.exec(cd)
  const fileName = m ? decodeURIComponent(m[1]) : name
  return new File([blob], fileName, { type: blob.type || 'application/octet-stream' })
}

// Canvas での自分の提出（本人の分だけ）。見られない時は available が false
export type MySubmission = {
  graded?: boolean
  available: boolean
  submitted_at: string | null
  attempt: number | null
  files: { name: string; size: number | null }[]
  grade: string | null
  score: number | null
  comments: { author: string; comment: string; created_at: string | null }[]
}

export type AdminStatus = {
  last_sync_at: string | null
  last_sync_age_sec: number | null
  last_error: string | null
  last_error_at: string | null
  fail_count: number
  interval_sec: number
  token_invalid: boolean
  user_count: number
  push_count: number
  course_count: number
  assignment_count: number
  canvas_linked_count: number
  canvas_invalid_count: number
  admin_token_expires_at: string | null
  // 運用者のトークンを最後に自動で延ばした時刻
  admin_token_last_extended_at: string | null
  // 期限の自動延長の止め弁（false なら全員分が止まる）
  token_auto_extend_enabled: boolean
  // 運用者のトークンの延長がうまくいっていない理由（null=正常）
  admin_token_extend_state: 'denied' | 'error' | null
}

export type TimetableStatus = {
  enabled: boolean
  year: number | null
  last_ok_at: string | null
  last_check_at: string | null
  last_error: string | null
  last_error_at: string | null
  fail_count: number
  next_retry_at: string | null
  auth_invalid: boolean
  last_summary: {
    year: number
    first_import: boolean
    total: number
    added: number
    removed: number
    changed: number
    suspicious: boolean
  } | null
  row_count: number
  active_row_count: number
  pending_change_count: number
}

export type TimetableSync = {
  status: 'ok' | 'unchanged' | 'failed' | 'auth_invalid'
  message: string
  summary: TimetableStatus['last_summary']
}

export type AdminCourse = {
  id: number
  name: string
  course_code: string | null
  display_name: string | null
  is_hidden: boolean
  is_default: boolean
  is_active: boolean
  selected_count: number
  term_label: string | null
  is_current: boolean
  is_past: boolean
}

export type AdminHealth = {
  problems: string[]
  attention: { user_id: number; display_name: string; problems: string[] }[]
  scheduled: {
    user_id: number
    display_name: string
    title: string
    submit_at: string
    status: 'pending' | 'submitting' | 'done' | 'failed'
    error: string | null
  }[]
  quiz_problems: { user_id: number; display_name: string; title: string; created_at: string; status: string }[]
  backup_last_ok_at: string | null
  backup_full_ok_at: string | null
  materials_bytes: number
  materials_max_bytes: number
}

export type AdminUser = {
  id: number
  display_name: string
  is_admin: boolean
  textbook_allowed?: boolean
  created_at: string
  last_seen_at: string | null
  push_count: number
  last_push_at: string | null
  course_ids: number[]
  canvas_linked: boolean
  // 連携の状態: ok（使える）/ invalid（切れている）。連携していなければ null
  canvas_status: 'ok' | 'invalid' | null
  canvas_expires_at: string | null
  // 期限の自動延長：本人のオン／オフ、最後に延ばした時刻、うまくいっていない理由
  canvas_auto_extend: boolean
  canvas_last_extended_at: string | null
  canvas_extend_state: 'denied' | 'error' | null
  // 小テストの自動提出：本人のオン／オフと、今その人が使えるか（サーバーの止め弁・運用者限定）
  quiz_auto_submit: boolean
  quiz_auto_available: boolean
  // ログイン中の端末（種類ごと）、課題の取得の状態、要対応
  devices: { kind: string; last_seen_at: string; app_version: string | null }[]
  sync_last_at: string | null
  sync_fail_count: number
  sync_error: string | null
  problems: string[]
}

// 運用者が確認する、連携メンバー本人の Canvas profile。DB には保存されない
export type AdminCanvasProfile = {
  user_id: number
  display_name: string
  canvas_name: string | null
  student_id: string | null
  login_id: string | null
  email: string | null
  // 一覧確認で、その人だけ取得に失敗した時の理由
  error: string | null
}

// 自分の Canvas 連携の状態。トークンは返ってこない
export type CanvasLink = {
  available: boolean
  linked: boolean
  status: 'ok' | 'invalid' | null
  linked_at: string | null
  initial_synced: boolean
  last_sync_at: string | null
  // トークンの期限（期限なし・まだ読めていなければ null）
  expires_at: string | null
  // 期限の自動延長：本人のオン／オフ（最初からオン）、最後に延ばした時刻、うまくいっていない理由（null=正常）
  auto_extend: boolean
  last_extended_at: string | null
  extend_state: 'denied' | 'error' | null
  // 運用者は .env のトークンで提出などができる（連携しなくてよい）
  admin_token: boolean
  token_page_url: string | null
}

export type QuarterPeriod = { year: number; quarter: number; start_date: string; end_date: string }

export type Quarters = {
  periods: QuarterPeriod[]
  current: {
    year: number
    quarter: number
    start_date: string
    end_date: string
    estimated: boolean
  } | null
  next_year_entered: boolean
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// 登録が外れた（401）ことを画面全体に知らせる。App が受けて登録画面に戻す
// （Canvas 側の 401 は別の fetch で扱うので、ここに来る 401 はこのアプリのセッション切れだけ）
export const UNAUTHORIZED_EVENT = 'kadai:unauthorized'
function notifyUnauthorized(status: number): void {
  if (status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await send(path, {
    ...init,
    credentials: 'include',
    headers: init?.body ? { 'Content-Type': 'application/json', ...init?.headers } : init?.headers,
  })
  if (!res.ok) {
    notifyUnauthorized(res.status)
    let detail = `通信に失敗しました（${res.status}）`
    try {
      const body = await res.json()
      if (typeof body?.detail === 'string') detail = body.detail
      // 入力の検証（422）：最初のメッセージだけ出す
      else if (Array.isArray(body?.detail) && typeof body.detail[0]?.msg === 'string')
        detail = body.detail[0].msg.replace(/^Value error, /, '')
    } catch {
      // JSON でないときはそのまま
    }
    throw new ApiError(res.status, detail)
  }
  if (res.status === 204) return undefined as T
  const body = (await res.json()) as T
  // 読むだけの通信は、画面が動いている途中なら、動き終わってから渡す
  if (!init?.method || init.method === 'GET') await calm()
  return body
}

// PDF を Canvas の課題に提出する（連携している人だけ）。本文は FormData なので request を通さない
async function submitAssignment(
  id: string,
  files: File[],
): Promise<{ submitted_files: number; submitted_at: string }> {
  const form = new FormData()
  for (const f of files) form.append('files', f, f.name)
  const res = await send(`/api/assignments/${encodeURIComponent(id)}/submit`, {
    method: 'POST',
    body: form,
    credentials: 'include',
  })
  if (!res.ok) {
    notifyUnauthorized(res.status)
    let detail = `提出に失敗しました（${res.status}）`
    try {
      const body = await res.json()
      if (typeof body?.detail === 'string') detail = body.detail
    } catch {
      // JSON でないときはそのまま
    }
    throw new ApiError(res.status, detail)
  }
  return res.json()
}

// 予約提出（解放されたら自動で提出する）の状態。ファイルの中身は返らない
export type ScheduleState = {
  // none / pending / submitting / done / failed / cancelled
  status: string
  submit_at: string | null
  attempts: number
  last_error: string | null
  finished_at: string | null
  file_names: string[]
}

async function scheduleCall(id: string, method: string, files?: File[]): Promise<ScheduleState> {
  const url = `/api/assignments/${encodeURIComponent(id)}/schedule-submit`
  let body: FormData | undefined
  if (files) {
    body = new FormData()
    for (const f of files) body.append('files', f, f.name)
  }
  const res = await send(url, { method, body, credentials: 'include' })
  if (!res.ok) {
    notifyUnauthorized(res.status)
    let detail = `予約できませんでした（${res.status}）`
    try {
      const j = await res.json()
      if (typeof j?.detail === 'string') detail = j.detail
    } catch {
      // JSON でないときはそのまま
    }
    throw new ApiError(res.status, detail)
  }
  return (await res.json()) as ScheduleState
}

export const api = {
  getSchedule: (id: string) => scheduleCall(id, 'GET'),
  createSchedule: (id: string, files: File[]) => scheduleCall(id, 'POST', files),
  cancelSchedule: (id: string) => scheduleCall(id, 'DELETE'),
  submitAssignment,
  downloadMaterial,
  downloadUnblocked,
  downloadBackup,
  downloadSlides,
  textbooks: () => request<Textbook[]>('/api/textbooks'),
  textbookUrl,
  downloadTextbook: (name: string, signal: AbortSignal) => downloadFile(textbookUrl(name), `${name}.pdf`, signal),
  textbookAnswers: (name: string, signal: AbortSignal) =>
    request<TextbookAnswers>(`/api/textbooks/answers?name=${encodeURIComponent(name)}`, { signal }),
  latestMaterials: () => request<LatestMaterial[]>('/api/materials/latest?slides=1'),
  materials: (courseId: number) => request<Materials>(`/api/courses/${courseId}/materials`),

  register: (token: string, displayName: string) =>
    request<Me>('/api/register', {
      method: 'POST',
      body: JSON.stringify({ token, display_name: displayName }),
    }),

  deviceLogin: (code: string) =>
    request<Me>('/api/device-login', { method: 'POST', body: JSON.stringify({ code }) }),

  createDeviceCode: () =>
    request<{ code: string; expires_at: string }>('/api/device-codes', { method: 'POST' }),

  me: () => request<Me>('/api/me'),

  patchMe: (patch: Partial<Me>) =>
    request<Me>('/api/me', { method: 'PATCH', body: JSON.stringify(patch) }),

  deleteMe: () => request<void>('/api/me', { method: 'DELETE' }),

  sessions: () => request<DeviceSession[]>('/api/me/sessions'),
  deleteSession: (id: number) => request<void>(`/api/me/sessions/${id}`, { method: 'DELETE' }),

  calendar: (start: string, end: string) =>
    request<CalendarDay[]>(`/api/calendar?start=${start}&end=${end}`),
  classNotices: () => request<ClassNotice[]>('/api/portal/class-notices'),
  calendarPeople: () => request<Person[]>('/api/calendar/people'),
  createEvent: (body: EventInput) =>
    request<CalendarEvent>('/api/calendar/events', { method: 'POST', body: JSON.stringify(body) }),
  updateEvent: (id: number, body: EventInput) =>
    request<CalendarEvent>(`/api/calendar/events/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteEvent: (id: number) => request<void>(`/api/calendar/events/${id}`, { method: 'DELETE' }),
  leaveEvent: (id: number) => request<void>(`/api/calendar/events/${id}/leave`, { method: 'POST' }),
  dismissExamHint: (courseId: number, lesson: number) =>
    request<void>('/api/calendar/exam-hints/dismiss', {
      method: 'POST',
      body: JSON.stringify({ course_id: courseId, lesson }),
    }),
  restoreExamHint: (courseId: number, lesson: number) =>
    request<void>(`/api/calendar/exam-hints/dismiss?course_id=${courseId}&lesson=${lesson}`, { method: 'DELETE' }),
  portalMessages: () => request<PortalMessage[]>('/api/portal/messages'),
  portalMessage: (id: number) => request<PortalMessageDetail>(`/api/portal/messages/${id}`),
  portalFileUrl: (id: number, index: number) => `/api/portal/messages/${id}/files/${index}`,
  weekTimetable: (quarter?: number) =>
    request<WeekTimetable>(`/api/timetable/week${quarter ? `?quarter=${quarter}` : ''}`),
  syllabusSearch: (query: SyllabusQuery) => {
    const params = new URLSearchParams()
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== '' && v !== null) params.set(k, String(v))
    }
    return request<SyllabusSearch>(`/api/syllabus?${params.toString()}`)
  },
  syllabusFilters: () => request<SyllabusFilters>('/api/syllabus/filters'),
  syllabusDetail: (year: number | string, code: string) =>
    request<SyllabusDetail>(`/api/syllabus/${year}/${encodeURIComponent(code)}`),
  courses: () => request<Course[]>('/api/courses'),

  assignments: (status: 'pending' | 'done' | 'muted') =>
    request<Assignment[]>(`/api/assignments?status=${status}`),

  assignment: (id: string) =>
    request<AssignmentDetail>(`/api/assignments/${encodeURIComponent(id)}`),

  mySubmission: (id: string) =>
    request<MySubmission>(`/api/assignments/${encodeURIComponent(id)}/my-submission`),

  classicSession: (id: string) => request<import('./quiz/classic').ClassicSession>(`/api/assignments/${encodeURIComponent(id)}/classic-session`),
  classicStart: (id: string) => request<import('./quiz/classic').ClassicSession>(`/api/assignments/${encodeURIComponent(id)}/classic-start`, { method: 'POST' }),
  classicSubmit: (id: string, body: unknown) => request<import('./quiz/classic').ClassicSession>(`/api/assignments/${encodeURIComponent(id)}/classic-submit`, { method: 'POST', body: JSON.stringify(body) }),
  quizInfo: (id: string, refresh = false) =>
    request<QuizInfo>(`/api/assignments/${encodeURIComponent(id)}/quiz-info${refresh ? '?refresh=true' : ''}`),
  quizAnswers: (id: string) => request<SharedAnswers>(`/api/assignments/${encodeURIComponent(id)}/quiz-answers`),
  patchNotes: () => request<PatchNote[]>('/api/patch-notes'),
  quizVerifiedAnswers: (id: string) => request<import('./quiz/classicAutofill').VerifiedAnswers>(`/api/assignments/${encodeURIComponent(id)}/quiz-responses/verified`),
  quizSuggestedAnswers: (id: string) => request<import('./quiz/bulkFill').SuggestedAnswers>(`/api/assignments/${encodeURIComponent(id)}/quiz-responses/suggested`),
  quizResponses: (id: string) => request<ResponseSummary>(`/api/assignments/${encodeURIComponent(id)}/quiz-responses`),
  quizResponsesDetail: (id: string) => request<ResponseDetail>(`/api/assignments/${encodeURIComponent(id)}/quiz-responses/detail`),
  refreshQuizAnswers: (id: string) => request<SharedAnswers>(`/api/assignments/${encodeURIComponent(id)}/quiz-answers/refresh`, { method: 'POST' }),

  // アプリ内で受けるための起動情報。受験は始まらない。トークンを含むので保存しない
  quizLaunch: (id: string) =>
    request<QuizLaunch>(`/api/assignments/${encodeURIComponent(id)}/quiz-launch`, { method: 'POST' }),

  // ログイン済みの直リンク（SSOを通らない）。1回限り・短時間で切れる。保存しない
  canvasOpen: (id: string) =>
    request<{ url: string }>(`/api/assignments/${encodeURIComponent(id)}/canvas-open`, { method: 'POST' }),

  setDone: (id: string, done: boolean) =>
    request<void>(`/api/assignments/${encodeURIComponent(id)}/done`, {
      method: done ? 'PUT' : 'DELETE',
    }),

  setMuted: (id: string, muted: boolean) =>
    request<void>(`/api/assignments/${encodeURIComponent(id)}/mute`, {
      method: muted ? 'PUT' : 'DELETE',
    }),

  vapidPublicKey: () => request<{ public_key: string }>('/api/push/vapid-public-key'),

  addPushSubscription: (body: {
    endpoint: string
    p256dh: string
    auth: string
    user_agent?: string
  }) => request<void>('/api/push/subscriptions', { method: 'POST', body: JSON.stringify(body) }),

  deletePushSubscription: (endpoint: string) =>
    request<void>('/api/push/subscriptions', {
      method: 'DELETE',
      body: JSON.stringify({ endpoint }),
    }),

  testPush: () => request<{ sent: number; removed: number }>('/api/push/test', { method: 'POST' }),

  canvasLink: () => request<CanvasLink>('/api/me/canvas'),
  putCanvasLink: (token: string) =>
    request<CanvasLink>('/api/me/canvas', { method: 'PUT', body: JSON.stringify({ token }) }),
  setCanvasAutoExtend: (autoExtend: boolean) =>
    request<CanvasLink>('/api/me/canvas', { method: 'PATCH', body: JSON.stringify({ auto_extend: autoExtend }) }),
  deleteCanvasLink: () => request<void>('/api/me/canvas', { method: 'DELETE' }),
  // 開いた時・更新した時に自分の分をすぐ取る（サーバー側で2分に1回まで）
  // force=true は提出した直後用（間隔を10秒に縮めて、提出済みをすぐ反映する）
  canvasRefresh: (force = false) =>
    request<{ refreshed: boolean }>(`/api/me/canvas/refresh${force ? '?force=true' : ''}`, { method: 'POST' }),

  adminStatus: () => request<AdminStatus>('/api/admin/status'),
  adminHealth: () => request<AdminHealth>('/api/admin/health'),
  adminAcademicDays: () => request<AcademicDay[]>('/api/admin/academic-days'),
  adminPortal: () => request<PortalStatus>('/api/admin/portal/status'),
  adminPortalSync: () => request<{ status: string }>('/api/admin/portal/sync', { method: 'POST' }),
  setPortalMessageVisibility: (id: number, visibility: 'auto' | 'show' | 'hide') =>
    request<void>(`/api/admin/portal/messages/${id}/visibility`, { method: 'PUT', body: JSON.stringify({ visibility }) }),
  addAcademicDay: (day: Omit<AcademicDay, 'id' | 'end_date'> & { end_date: string | null }) =>
    request<AcademicDay>('/api/admin/academic-days', { method: 'POST', body: JSON.stringify(day) }),
  deleteAcademicDay: (id: number) => request<void>(`/api/admin/academic-days/${id}`, { method: 'DELETE' }),
  adminTimetable: () => request<TimetableStatus>('/api/admin/timetable'),
  adminTimetableSync: () => request<TimetableSync>('/api/admin/timetable/sync', { method: 'POST' }),
  adminCourses: () => request<AdminCourse[]>('/api/admin/courses'),
  patchAdminCourse: (id: number, patch: Partial<AdminCourse>) =>
    request<AdminCourse>(`/api/admin/courses/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),
  setTextbookAccess: (id: number, allowed: boolean) =>
    request<boolean>(`/api/admin/users/${id}/textbooks`, { method: 'PUT', body: JSON.stringify({ allowed }) }),
  adminUsers: () => request<AdminUser[]>('/api/admin/users'),
  adminCanvasProfile: (userId: number) =>
    request<AdminCanvasProfile>(`/api/admin/users/${userId}/canvas-profile`),
  adminCanvasProfiles: () => request<AdminCanvasProfile[]>('/api/admin/canvas-profiles'),
  putAdminUserCourses: (userId: number, courseIds: number[]) =>
    request<AdminUser>(`/api/admin/users/${userId}/courses`, {
      method: 'PUT',
      body: JSON.stringify({ course_ids: courseIds }),
    }),
  // ログインが外れたメンバーに渡すワンタイムコード（有効24時間）
  createAdminDeviceCode: (userId: number) =>
    request<{ code: string; expires_at: string }>(`/api/admin/users/${userId}/device-code`, {
      method: 'POST',
    }),
  deleteAdminUser: (userId: number) =>
    request<void>(`/api/admin/users/${userId}`, { method: 'DELETE' }),
  adminViewLogs: () => request<AdminViewLog[]>('/api/admin/view-logs'),
  adminBlocks: () => request<number[]>('/api/admin/canvas-blocks'),
  unblock: (id: number) => request<void>('/api/admin/canvas-blocks/' + id, { method: 'DELETE' }),
  adminQuarters: () => request<Quarters>('/api/admin/quarters'),
  putAdminQuarters: (
    year: number,
    periods: { quarter: number; start_date: string; end_date: string }[],
  ) =>
    request<Quarters>('/api/admin/quarters', {
      method: 'PUT',
      body: JSON.stringify({ year, periods }),
    }),

}
