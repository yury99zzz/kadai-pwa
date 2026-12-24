import { useCallback, useEffect, useState } from 'react'

import {
  api,
  type AdminCanvasProfile,
  type AdminCourse,
  type AdminStatus,
  type AdminUser,
  type AdminViewLog,
  type Invite,
  type Quarters,
  type TimetableStatus,
} from './../api'
import AcademicDaysCard from './AcademicDaysCard'
import PortalCard from './PortalCard'
import { daysLeftText, formatFull } from './../time'
import { adminExtendSummary, userExtendSummary } from './../tokenExtend'
import Icon from '../Icon'
import { CardTitle, Loading, PageHeader } from '../ui'

// 状況の「トークンの自動延長」（全体の止め弁と、運用者のトークンの延長の状態）
function AdminExtendRow({ status }: { status: AdminStatus }) {
  const s = adminExtendSummary({
    enabled: status.token_auto_extend_enabled,
    lastExtendedAt: status.admin_token_last_extended_at,
    state: status.admin_token_extend_state,
  })
  return (
    <div className="row">
      <label>トークンの自動延長</label>
      <span className={s.tone} data-testid="admin-extend">
        {s.text}
      </span>
    </div>
  )
}

type Tab = 'status' | 'courses' | 'users' | 'invites' | 'quarters'

export default function AdminPage() {
  const [tab, setTab] = useState<Tab>('status')
  const [status, setStatus] = useState<AdminStatus | null>(null)
  const [courses, setCourses] = useState<AdminCourse[] | null>(null)
  const [users, setUsers] = useState<AdminUser[] | null>(null)
  const [invites, setInvites] = useState<Invite[] | null>(null)
  const [quarters, setQuarters] = useState<Quarters | null>(null)
  const [timetable, setTimetable] = useState<TimetableStatus | null>(null)
  const [timetableBusy, setTimetableBusy] = useState(false)
  const [timetableMessage, setTimetableMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  // メンバーごとのCanvas profile確認結果（確認中・エラーは文字列で持つ）。DB には保存しない
  const [canvasProfiles, setCanvasProfiles] = useState<Record<number, AdminCanvasProfile | string>>(
    {},
  )

  async function loadCanvasProfile(userId: number) {
    setCanvasProfiles((prev) => ({ ...prev, [userId]: '確認中…' }))
    try {
      const profile = await api.adminCanvasProfile(userId)
      setCanvasProfiles((prev) => ({ ...prev, [userId]: profile }))
    } catch (e) {
      setCanvasProfiles((prev) => ({
        ...prev,
        [userId]: e instanceof Error ? e.message : '確認できませんでした',
      }))
    }
  }

  // 連携している全員の学籍番号一覧（名前と学籍番号）。DBには保存しない
  const [canvasProfileList, setCanvasProfileList] = useState<AdminCanvasProfile[] | null>(null)
  const [canvasProfileListLoading, setCanvasProfileListLoading] = useState(false)

  async function loadAllCanvasProfiles() {
    setCanvasProfileListLoading(true)
    setError(null)
    try {
      setCanvasProfileList(await api.adminCanvasProfiles())
    } catch (e) {
      setError(e instanceof Error ? e.message : '一覧を取得できませんでした')
    } finally {
      setCanvasProfileListLoading(false)
    }
  }

  const load = useCallback(async (which: Tab) => {
    setError(null)
    try {
      if (which === 'status') {
        const [status, timetable, quarters] = await Promise.all([
          api.adminStatus(),
          api.adminTimetable(),
          api.adminQuarters(),
        ])
        setStatus(status)
        setTimetable(timetable)
        setQuarters(quarters)
      }
      if (which === 'courses') setCourses(await api.adminCourses())
      if (which === 'users') {
        const [users, courses] = await Promise.all([api.adminUsers(), api.adminCourses()])
        setUsers(users)
        setCourses(courses)
      }
      if (which === 'invites') setInvites(await api.adminInvites())
      if (which === 'quarters') setQuarters(await api.adminQuarters())
    } catch (e) {
      setError(e instanceof Error ? e.message : '読み込めませんでした')
    }
  }, [])

  useEffect(() => {
    void load(tab)
  }, [tab, load])

  async function syncTimetable() {
    setTimetableBusy(true)
    setTimetableMessage(null)
    setError(null)
    try {
      const r = await api.adminTimetableSync()
      const label: Record<string, string> = {
        ok: '取得しました',
        unchanged: '前回から変わっていません',
        failed: '取得に失敗しました',
        auth_invalid: 'Google の許可が無効です',
      }
      setTimetableMessage(
        r.summary && r.status === 'ok'
          ? `${label.ok}（${r.summary.total}行 / 変更${r.summary.changed}・追加${r.summary.added}・削除${r.summary.removed}）`
          : `${label[r.status] ?? r.status}${r.message ? `：${r.message}` : ''}`,
      )
      setTimetable(await api.adminTimetable())
    } catch (e) {
      setError(e instanceof Error ? e.message : '取得できませんでした')
    } finally {
      setTimetableBusy(false)
    }
  }

  async function patchCourse(id: number, patch: Partial<AdminCourse>) {
    try {
      const updated = await api.patchAdminCourse(id, patch)
      setCourses((prev) => prev?.map((c) => (c.id === id ? updated : c)) ?? null)
    } catch (e) {
      setError(e instanceof Error ? e.message : '変更できませんでした')
    }
  }

  // 招待コードの期限（日数。0 は期限なし）と、コピーした直後のコード（「コピーしました」を出す）
  const [inviteDays, setInviteDays] = useState(14)
  // コードが外に漏れても使い放題にならないよう、使える人数を決めて発行する
  const [inviteUses, setInviteUses] = useState(5)
  const [copiedCode, setCopiedCode] = useState<string | null>(null)

  async function copyInvite(code: string) {
    try {
      await navigator.clipboard.writeText(code)
      setCopiedCode(code)
      window.setTimeout(() => setCopiedCode((c) => (c === code ? null : c)), 2000)
    } catch {
      setError('コピーできませんでした。コードを長押しして選んでください。')
    }
  }

  async function newInvite() {
    try {
      await api.createInvite(inviteDays === 0 ? null : inviteDays, inviteUses === 0 ? null : inviteUses)
      setInvites(await api.adminInvites())
    } catch (e) {
      setError(e instanceof Error ? e.message : '発行できませんでした')
    }
  }

  async function revoke(code: string) {
    try {
      await api.revokeInvite(code)
      setInvites(await api.adminInvites())
    } catch (e) {
      setError(e instanceof Error ? e.message : '無効化できませんでした')
    }
  }

  // ログインが外れたメンバーに渡すワンタイムコード（発行した分だけ、この画面の間だけ出す）
  const [loginCodes, setLoginCodes] = useState<Record<number, { code: string; expires_at: string }>>({})

  async function issueLoginCode(userId: number) {
    setError(null)
    try {
      const issued = await api.createAdminDeviceCode(userId)
      setLoginCodes((prev) => ({ ...prev, [userId]: issued }))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'コードを発行できませんでした')
    }
  }

  async function removeUser(u: AdminUser) {
    if (!window.confirm(`${u.display_name} の登録を削除します。よろしいですか？`)) return
    try {
      await api.deleteAdminUser(u.id)
      setUsers(await api.adminUsers())
    } catch (e) {
      setError(e instanceof Error ? e.message : '削除できませんでした')
    }
  }

  const renderCourse = (c: AdminCourse) => (
        <div className="card" key={c.id}>
          <p className="title">{c.name}</p>
          <div className="meta">
            <span>{c.course_code ?? '—'}</span>
            {c.term_label && <span>{c.term_label}</span>}
            {c.is_current && <span className="badge ok">今のQ</span>}
            <span>{c.selected_count}人が選択</span>
            {!c.is_active && <span>（一覧から消えたコース）</span>}
          </div>
          <label className="field" style={{ marginTop: 8 }}>
            <span>表示名（短い名前）</span>
            <input
              type="text"
              defaultValue={c.display_name ?? ''}
              placeholder={c.name}
              onBlur={(e) => {
                if (e.target.value !== (c.display_name ?? '')) {
                  void patchCourse(c.id, { display_name: e.target.value })
                }
              }}
            />
          </label>
          <div className="row">
            <input
              id={`hidden-${c.id}`}
              type="checkbox"
              checked={c.is_hidden}
              onChange={(e) => void patchCourse(c.id, { is_hidden: e.target.checked })}
            />
            <label htmlFor={`hidden-${c.id}`}>一覧に出さない（非表示）</label>
          </div>
          <div className="row">
            <input
              id={`default-${c.id}`}
              type="checkbox"
              checked={c.is_default}
              onChange={(e) => void patchCourse(c.id, { is_default: e.target.checked })}
            />
            <label htmlFor={`default-${c.id}`}>新しく登録した人に最初からチェックを入れる</label>
          </div>
        </div>
  )

  const inviteTable = (list: Invite[]) => (
          <div className="card">
            <table className="admin">
              <thead>
                <tr>
                  <th>コード</th>
                  <th>期限</th>
                  <th>使用</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {list.map((i) => (
                  <tr key={i.code}>
                    <td style={{ textDecoration: i.revoked ? 'line-through' : undefined }}>
                      {i.code}
                    </td>
                    <td>{i.expires_at ? formatFull(i.expires_at) : '期限なし'}</td>
                    <td>
                      {i.used_count}
                      {i.max_uses ? ` / ${i.max_uses}` : ''}
                    </td>
                    <td>
                      {!i.revoked && (
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                          <button onClick={() => void copyInvite(i.code)}>
                            {copiedCode === i.code ? 'コピーしました' : 'コピー'}
                          </button>
                          <button onClick={() => void revoke(i.code)}>無効化</button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
  )

  const isInviteActive = (i: Invite) =>
    !i.revoked &&
    (!i.expires_at || new Date(i.expires_at).getTime() > Date.now()) &&
    (!i.max_uses || i.used_count < i.max_uses)
  const activeInvites = (invites ?? []).filter(isInviteActive)
  const inactiveInvites = (invites ?? []).filter((i) => !isInviteActive(i))

  return (
    <>
      <PageHeader
        title="管理"
        back={{ to: '/menu', label: 'メニュー' }}
        action={
          <button className="icon-btn" aria-label="更新" title="更新" onClick={() => void load(tab)}>
            <Icon name="refresh" size={20} />
          </button>
        }
      />

      <div className="tabs" role="tablist">
        {(
          [
            ['status', '状況'],
            ['courses', 'コース'],
            ['users', 'メンバー'],
            ['invites', '招待'],
            ['quarters', '授業日程'],
          ] as const
        ).map(([key, label]) => (
          <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>

      {error && <div className="error">{error}</div>}

      {tab === 'status' &&
        (status === null ? (
          <Loading />
        ) : (
          <>
            {status.token_invalid && (
              <div className="error">
                Canvas のトークンが無効です。取得が止まっています。.env を差し替えてください。
              </div>
            )}
            <div className="card">
              <div className="row">
                <label>最終取得</label>
                <span>
                  {formatFull(status.last_sync_at)}
                  {status.last_sync_age_sec !== null && `（${status.last_sync_age_sec}秒前）`}
                </span>
              </div>
              <div className="row">
                <label>取得間隔</label>
                <span>{status.interval_sec}秒</span>
              </div>
              <div className="row">
                <label>連続失敗</label>
                <span>{status.fail_count}回</span>
              </div>
              <div className="row">
                <label>登録者</label>
                <span>{status.user_count}人</span>
              </div>
              <div className="row">
                <label>通知の送り先</label>
                <span>{status.push_count}件</span>
              </div>
              <div className="row">
                <label>コース</label>
                <span>{status.course_count}件</span>
              </div>
              <div className="row">
                <label>課題</label>
                <span>{status.assignment_count}件</span>
              </div>
              {status.admin_token_expires_at && (
                <div className="row">
                  <label>運用者のトークンの期限</label>
                  <span>
                    {formatFull(status.admin_token_expires_at)}（{daysLeftText(status.admin_token_expires_at)}）
                  </span>
                </div>
              )}
              <AdminExtendRow status={status} />
              <div className="row">
                <label>Canvas連携</label>
                <span>
                  {status.canvas_linked_count}人
                  {status.canvas_invalid_count > 0 && `（切れている：${status.canvas_invalid_count}人）`}
                </span>
              </div>
              {quarters?.current && (
                <div className="row">
                  <label>今のQ</label>
                  <span>
                    {quarters.current.year}年度 {quarters.current.quarter}Q
                    {quarters.current.estimated && '（推定）'}
                  </span>
                </div>
              )}
            </div>
            {timetable && (
              <>
                {timetable.auth_invalid && (
                  <div className="error">
                    時間割を読む Google の許可が無効です。scripts/google_auth.py でやり直し、「今すぐ取得」を押してください。
                  </div>
                )}
                <div className="card">
                  <CardTitle>学部時間割（教室）</CardTitle>
                  {!timetable.enabled ? (
                    <div className="row">
                      <span className="muted">取り込みは設定されていません（.env の GOOGLE_*）。</span>
                    </div>
                  ) : (
                    <>
                      <div className="row">
                        <label>最終取得</label>
                        <span>{timetable.last_ok_at ? formatFull(timetable.last_ok_at) : 'まだありません'}</span>
                      </div>
                      <div className="row">
                        <label>行数</label>
                        <span>
                          {timetable.active_row_count}行
                          {timetable.year && `（${timetable.year}年度）`}
                        </span>
                      </div>
                      {timetable.last_summary && (
                        <div className="row">
                          <label>直近の反映</label>
                          <span>
                            変更{timetable.last_summary.changed}・追加{timetable.last_summary.added}・削除
                            {timetable.last_summary.removed}
                            {timetable.last_summary.suspicious && '（変更が多すぎるため通知なし）'}
                          </span>
                        </div>
                      )}
                      <div className="row">
                        <label>通知待ちの変更</label>
                        <span>{timetable.pending_change_count}件</span>
                      </div>
                      <div className="row">
                        <label>連続失敗</label>
                        <span>{timetable.fail_count}回</span>
                      </div>
                      {timetable.last_error && (
                        <div className="row">
                          <span className="muted">{timetable.last_error}</span>
                        </div>
                      )}
                      <div className="btn-row">
                        <button onClick={() => void syncTimetable()} disabled={timetableBusy}>
                          {timetableBusy ? '取得中…' : '今すぐ取得'}
                        </button>
                      </div>
                      {timetableMessage && <div className="notice">{timetableMessage}</div>}
                    </>
                  )}
                </div>
              </>
            )}
            <PortalCard onError={setError} />
            {quarters && !quarters.next_year_entered && new Date().getMonth() + 1 >= 2 &&
              new Date().getMonth() + 1 <= 4 && (
                <div className="error">
                  来年度のQの日程が未入力です。大学の授業日程を見て「Q日程」から入力してください。
                </div>
              )}
            {status.last_error && (
              <div className="card">
                <CardTitle>直近のエラー（{formatFull(status.last_error_at)}）</CardTitle>
                <p className="wrap-any">{status.last_error}</p>
              </div>
            )}
          </>
        ))}

      {tab === 'quarters' && <QuartersTab quarters={quarters} onSaved={setQuarters} onError={setError} />}

      {tab === 'courses' &&
        (courses === null ? (
          <Loading />
        ) : (
          <>
            {courses.filter((c) => !c.is_past).map(renderCourse)}
            {courses.some((c) => c.is_past) && (
              <details className="fold">
                <summary>過去のQのコース（{courses.filter((c) => c.is_past).length}件）</summary>
                {courses.filter((c) => c.is_past).map(renderCourse)}
              </details>
            )}
          </>
        ))}

      {tab === 'users' && (
        <div className="card">
          <div className="btn-row">
            <button disabled={canvasProfileListLoading} onClick={() => void loadAllCanvasProfiles()}>
              {canvasProfileListLoading ? '確認中…' : 'Canvas連携済み全員の学籍番号一覧を表示'}
            </button>
          </div>
          {canvasProfileList !== null && (
            <table className="admin">
              <thead>
                <tr>
                  <th>名前</th>
                  <th>学籍番号</th>
                  <th>メール</th>
                </tr>
              </thead>
              <tbody>
                {canvasProfileList.map((p) => (
                  <tr key={p.user_id}>
                    <td>{p.display_name}</td>
                    <td>{p.error ? <span className="muted">{p.error}</span> : p.student_id ?? '（未設定）'}</td>
                    <td>{p.error ? '' : p.email ?? '（未設定）'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <ViewLogs />
        </div>
      )}

      {tab === 'users' &&
        (users === null ? (
          <Loading />
        ) : (
          users.map((u) => (
            <div className="card" key={u.id}>
              <p className="title">
                {u.display_name}
                {u.is_admin && <span className="muted">（運用者）</span>}
              </p>
              <div className="meta">
                <span>登録 {formatFull(u.created_at)}</span>
                {u.push_count === 0 ? (
                  <span className="badge">通知オフ</span>
                ) : (
                  <span>通知先 {u.push_count}件</span>
                )}
                <span>
                  最後に通知が届いた：{u.last_push_at ? formatFull(u.last_push_at) : 'まだ'}
                </span>
                {u.last_seen_at && <span>最後に開いた：{formatFull(u.last_seen_at)}</span>}
                <span>コース {u.course_ids.length}件</span>
                {u.canvas_status === 'invalid' && <span className="badge warn">Canvas連携が切れています</span>}
                {u.canvas_status === 'ok' && (
                  <span>
                    Canvas連携：有効
                    {u.canvas_expires_at && `（期限 ${formatFull(u.canvas_expires_at)}・${daysLeftText(u.canvas_expires_at)}）`}
                  </span>
                )}
                {u.canvas_status !== null && (
                  <>
                    <span data-testid={`user-extend-${u.id}`}>{userExtendSummary(u).text}</span>
                    {userExtendSummary(u).badge && <span className="badge warn">{userExtendSummary(u).badge}</span>}
                  </>
                )}
                {u.canvas_status === null && <span className="muted">Canvas連携：なし</span>}
                <span data-testid={`user-quiz-auto-${u.id}`}>
                  小テスト自動提出：{u.quiz_auto_submit ? 'オン' : 'オフ'}
                  {u.quiz_auto_submit && !u.quiz_auto_available && '（今は使えない設定のため動きません）'}
                </span>
              </div>
              <details style={{ marginTop: 8 }}>
                <summary className="muted">選択コースを変える</summary>
                {(courses ?? [])
                  .filter((c) => c.is_active)
                  .map((c) => (
                    <div className="row" key={c.id}>
                      <input
                        type="checkbox"
                        id={`u${u.id}c${c.id}`}
                        checked={u.course_ids.includes(c.id)}
                        onChange={async (e) => {
                          const next = e.target.checked
                            ? [...u.course_ids, c.id]
                            : u.course_ids.filter((x) => x !== c.id)
                          try {
                            const updated = await api.putAdminUserCourses(u.id, next)
                            setUsers((prev) =>
                              prev?.map((x) => (x.id === u.id ? updated : x)) ?? null,
                            )
                          } catch (err) {
                            setError(err instanceof Error ? err.message : '変更できませんでした')
                          }
                        }}
                      />
                      <label htmlFor={`u${u.id}c${c.id}`}>{c.display_name || c.name}</label>
                    </div>
                  ))}
              </details>
              {u.canvas_linked && (
                <div style={{ marginTop: 8 }}>
                  <div className="btn-row" style={{ marginBottom: 0 }}>
                    <button onClick={() => void loadCanvasProfile(u.id)}>
                      Canvas上の学籍番号・メールを確認
                    </button>
                  </div>
                  {canvasProfiles[u.id] !== undefined &&
                    (typeof canvasProfiles[u.id] === 'string' ? (
                      <p className="muted">{canvasProfiles[u.id] as string}</p>
                    ) : (
                      (() => {
                        const p = canvasProfiles[u.id] as AdminCanvasProfile
                        return (
                          <div className="meta">
                            <span>学籍番号：{p.student_id ?? '（未設定）'}</span>
                            <span>ログインID：{p.login_id ?? '（未設定）'}</span>
                            <span>メール：{p.email ?? '（未設定）'}</span>
                          </div>
                        )
                      })()
                    ))}
                </div>
              )}
              <div style={{ marginTop: 8 }}>
                <div className="btn-row" style={{ marginBottom: 0 }}>
                  <button onClick={() => void issueLoginCode(u.id)}>ログイン用コードを発行</button>
                </div>
                {loginCodes[u.id] && (
                  <div className="notice">
                    <span className="code">{loginCodes[u.id].code}</span>
                    <div className="muted">
                      {formatFull(loginCodes[u.id].expires_at)} まで・1回だけ使えます。本人に伝えて、
                      登録画面の「端末を追加する」に入れてもらってください（ログインが外れた時・機種変更の時）。
                    </div>
                  </div>
                )}
              </div>
              {!u.is_admin && (
                <div className="btn-row" style={{ marginBottom: 0 }}>
                  <button className="danger" onClick={() => void removeUser(u)}>
                    登録を削除
                  </button>
                </div>
              )}
            </div>
          ))
        ))}

      {tab === 'invites' && (
        <>
          <div className="btn-row" style={{ alignItems: 'center' }}>
            <select
              aria-label="招待コードの期限"
              value={inviteDays}
              onChange={(e) => setInviteDays(Number(e.target.value))}
              style={{ width: 'auto' }}
            >
              <option value={7}>7日間</option>
              <option value={14}>14日間</option>
              <option value={30}>30日間</option>
              <option value={0}>期限なし</option>
            </select>
            <select
              aria-label="招待コードを使える人数"
              value={inviteUses}
              onChange={(e) => setInviteUses(Number(e.target.value))}
              style={{ width: 'auto' }}
            >
              <option value={1}>1人まで</option>
              <option value={5}>5人まで</option>
              <option value={10}>10人まで</option>
              <option value={0}>人数の上限なし</option>
            </select>
            <button className="primary" onClick={() => void newInvite()}>
              新しい招待コードを発行
            </button>
          </div>
          {invites === null ? (
            <Loading />
          ) : invites.length === 0 ? (
            <div className="card">まだ招待コードがありません。</div>
          ) : (
            <>
              {inviteTable(activeInvites)}
              {inactiveInvites.length > 0 && (
                <details className="fold">
                  <summary>使えないコード（期限切れ・使い切り・無効化。{inactiveInvites.length}件）</summary>
                  {inviteTable(inactiveInvites)}
                </details>
              )}
            </>
          )}
        </>
      )}
    </>
  )
}

// 運用者がメンバー本人の情報を見た記録（日時と相手だけ。中身は残さない）
function ViewLogs() {
  const [logs, setLogs] = useState<AdminViewLog[] | null>(null)
  const [failed, setFailed] = useState(false)
  return (
    <details
      onToggle={(e) => {
        if (!e.currentTarget.open) return
        setFailed(false)
        api.adminViewLogs().then(setLogs).catch(() => setFailed(true))
      }}
    >
      <summary className="muted">メンバーの情報を見た記録</summary>
      {failed && <p className="error">読み込めませんでした。</p>}
      {logs?.length === 0 && <p className="muted">まだありません。</p>}
      {logs?.map((l) => (
        <p className="muted" key={l.id}>
          {formatFull(l.created_at)}　{l.target_name}　
          {l.kind === 'login_code' ? 'ログイン用コードの発行' : '学籍番号・メールなどの確認'}
        </p>
      ))}
    </details>
  )
}

// 年度ごとのQの期間。Canvas にないので、大学の授業日程（毎年3月に公開）を見て入れる
function QuartersTab({
  quarters,
  onSaved,
  onError,
}: {
  quarters: Quarters | null
  onSaved: (q: Quarters) => void
  onError: (msg: string | null) => void
}) {
  const latest = quarters?.periods.reduce((y, p) => Math.max(y, p.year), 0) ?? 0
  const [year, setYear] = useState<number>(latest ? latest + 1 : new Date().getFullYear())
  const [rows, setRows] = useState(
    [1, 2, 3, 4].map((q) => ({ quarter: q, start_date: '', end_date: '' })),
  )
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)

  // 選んだ年度が入力済みなら、その値を入れておく
  useEffect(() => {
    const existing = quarters?.periods.filter((p) => p.year === year) ?? []
    setRows(
      [1, 2, 3, 4].map((q) => {
        const p = existing.find((e) => e.quarter === q)
        return { quarter: q, start_date: p?.start_date ?? '', end_date: p?.end_date ?? '' }
      }),
    )
  }, [year, quarters])

  if (quarters === null) return <Loading />

  const years = Array.from(new Set(quarters.periods.map((p) => p.year))).sort()

  async function save() {
    onError(null)
    setSaved(false)
    setBusy(true)
    try {
      onSaved(await api.putAdminQuarters(year, rows))
      setSaved(true)
    } catch (e) {
      onError(e instanceof Error ? e.message : '保存できませんでした')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className="card">
        <p className="muted">
          今のQ：
          {quarters.current
            ? `${quarters.current.year}年度 ${quarters.current.quarter}Q（${quarters.current.start_date}〜${quarters.current.end_date}）${quarters.current.estimated ? '・前年の日付から推定' : ''}`
            : '未設定'}
        </p>
        {years.map((y) => (
          <div key={y} className="meta" style={{ marginBottom: 4 }}>
            <strong>{y}年度</strong>
            {quarters.periods
              .filter((p) => p.year === y)
              .map((p) => (
                <span key={p.quarter}>
                  {p.quarter}Q {p.start_date.slice(5)}〜{p.end_date.slice(5)}
                </span>
              ))}
          </div>
        ))}
      </div>

      <div className="card">
        <label className="field">
          <span>入力する年度（4月始まり）</span>
          <input
            type="number"
            value={year}
            min={2020}
            max={2100}
            onChange={(e) => setYear(Number(e.target.value))}
          />
        </label>
        {rows.map((r, i) => (
          <div key={r.quarter} style={{ display: 'flex', gap: 8, alignItems: 'flex-end' }}>
            <span style={{ width: 28, paddingBottom: 18 }}>{r.quarter}Q</span>
            {(['start_date', 'end_date'] as const).map((k) => (
              <label className="field" style={{ flex: 1 }} key={k}>
                <span>{k === 'start_date' ? '最初の授業' : '最後の授業'}</span>
                <input
                  type="date"
                  value={r[k]}
                  onChange={(e) =>
                    setRows((prev) => prev.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))
                  }
                />
              </label>
            ))}
          </div>
        ))}
        {saved && <div className="notice">保存しました。</div>}
        <button
          className="primary"
          disabled={busy || rows.some((r) => !r.start_date || !r.end_date)}
          onClick={() => void save()}
        >
          {year}年度の日程を保存
        </button>
        <p className="muted" style={{ marginBottom: 0 }}>
          日程は生産工学部の「授業日程」PDF（毎年3月ごろ公開）で確認できます。
        </p>
      </div>
      <AcademicDaysCard onError={onError} />
    </>
  )
}
