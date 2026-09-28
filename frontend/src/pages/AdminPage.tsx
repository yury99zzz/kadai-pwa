import { useCallback, useEffect, useState } from 'react'

import {
  api,
  type AdminCourse,
  type AdminStatus,
  type AdminUser,
  type Invite,
} from './../api'
import { formatFull } from './../time'

type Tab = 'status' | 'courses' | 'users' | 'invites'

export default function AdminPage() {
  const [tab, setTab] = useState<Tab>('status')
  const [status, setStatus] = useState<AdminStatus | null>(null)
  const [courses, setCourses] = useState<AdminCourse[] | null>(null)
  const [users, setUsers] = useState<AdminUser[] | null>(null)
  const [invites, setInvites] = useState<Invite[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async (which: Tab) => {
    setError(null)
    try {
      if (which === 'status') setStatus(await api.adminStatus())
      if (which === 'courses') setCourses(await api.adminCourses())
      if (which === 'users') {
        setUsers(await api.adminUsers())
        setCourses(await api.adminCourses())
      }
      if (which === 'invites') setInvites(await api.adminInvites())
    } catch (e) {
      setError(e instanceof Error ? e.message : '読み込めませんでした')
    }
  }, [])

  useEffect(() => {
    void load(tab)
  }, [tab, load])

  async function patchCourse(id: number, patch: Partial<AdminCourse>) {
    try {
      const updated = await api.patchAdminCourse(id, patch)
      setCourses((prev) => prev?.map((c) => (c.id === id ? updated : c)) ?? null)
    } catch (e) {
      setError(e instanceof Error ? e.message : '変更できませんでした')
    }
  }

  async function newInvite() {
    try {
      await api.createInvite(14, null)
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

  async function removeUser(u: AdminUser) {
    if (!window.confirm(`${u.display_name} の登録を削除します。よろしいですか？`)) return
    try {
      await api.deleteAdminUser(u.id)
      setUsers(await api.adminUsers())
    } catch (e) {
      setError(e instanceof Error ? e.message : '削除できませんでした')
    }
  }

  return (
    <>
      <header className="top">
        <h1>管理</h1>
        <button onClick={() => void load(tab)}>更新</button>
      </header>

      <div className="tabs">
        {(
          [
            ['status', '状況'],
            ['courses', 'コース'],
            ['users', 'メンバー'],
            ['invites', '招待'],
          ] as const
        ).map(([key, label]) => (
          <button key={key} aria-selected={tab === key} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>

      {error && <div className="error">{error}</div>}

      {tab === 'status' &&
        (status === null ? (
          <p className="muted">読み込み中…</p>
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
            </div>
            {status.last_error && (
              <div className="card">
                <p className="muted" style={{ marginTop: 0 }}>
                  直近のエラー（{formatFull(status.last_error_at)}）
                </p>
                <p style={{ marginBottom: 0, overflowWrap: 'anywhere' }}>{status.last_error}</p>
              </div>
            )}
          </>
        ))}

      {tab === 'courses' &&
        (courses === null ? (
          <p className="muted">読み込み中…</p>
        ) : (
          courses.map((c) => (
            <div className="card" key={c.id}>
              <p className="title">{c.name}</p>
              <div className="meta">
                <span>{c.course_code ?? '—'}</span>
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
          ))
        ))}

      {tab === 'users' &&
        (users === null ? (
          <p className="muted">読み込み中…</p>
        ) : (
          users.map((u) => (
            <div className="card" key={u.id}>
              <p className="title">
                {u.display_name}
                {u.is_admin && <span className="muted">（運用者）</span>}
              </p>
              <div className="meta">
                <span>登録 {formatFull(u.created_at)}</span>
                <span>通知先 {u.push_count}件</span>
                <span>コース {u.course_ids.length}件</span>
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
          <div className="btn-row">
            <button className="primary" onClick={() => void newInvite()}>
              新しい招待コードを発行（14日間）
            </button>
          </div>
          {invites === null ? (
            <p className="muted">読み込み中…</p>
          ) : invites.length === 0 ? (
            <div className="card">まだ招待コードがありません。</div>
          ) : (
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
                  {invites.map((i) => (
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
                          <button onClick={() => void revoke(i.code)}>無効化</button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </>
  )
}
