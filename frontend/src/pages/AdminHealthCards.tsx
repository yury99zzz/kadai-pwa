import type { AdminHealth } from '../api'
import { formatFull } from '../time'
import { CardTitle } from '../ui'

const SCHEDULED_LABEL = { pending: '待機中', submitting: '提出中', done: '提出した', failed: '失敗' } as const

const gb = (bytes: number) => `${(bytes / 1024 ** 3).toFixed(1)}GB`

// 手を打つ必要があるものを、状況の一番上にまとめる
export function AttentionCard({ health, onOpenMembers }: { health: AdminHealth; onOpenMembers: () => void }) {
  const count = health.problems.length + health.attention.length
  return (
    <div className="card">
      <CardTitle>要対応{count > 0 && ` ${count}件`}</CardTitle>
      {count === 0 && <p className="muted">ありません。</p>}
      {health.problems.map((p) => (
        <div className="error" key={p}>
          {p}
        </div>
      ))}
      {health.attention.map((a) => (
        <div className="row stack" key={a.user_id}>
          <label>{a.display_name}</label>
          <span>{a.problems.join('、')}</span>
        </div>
      ))}
      {health.attention.length > 0 && (
        <div className="btn-row">
          <button onClick={onOpenMembers}>メンバーを開く</button>
        </div>
      )}
    </div>
  )
}

// 予約提出と、止まった小テストの自動提出
export function SubmitCard({ health }: { health: AdminHealth }) {
  return (
    <div className="card">
      <CardTitle>予約提出・小テスト自動提出</CardTitle>
      {health.scheduled.length === 0 && health.quiz_problems.length === 0 && (
        <p className="muted">予約も、止まった自動提出もありません。</p>
      )}
      {health.scheduled.map((s) => (
        <div className="row stack" key={`${s.user_id}-${s.title}-${s.submit_at}`}>
          <label>
            {s.display_name}　{s.title}
          </label>
          <span className={s.status === 'failed' ? 'badge warn' : 'muted'}>
            {SCHEDULED_LABEL[s.status]}（{formatFull(s.submit_at)}）
          </span>
          {s.error && <span className="muted wrap-any">{s.error}</span>}
        </div>
      ))}
      {health.quiz_problems.map((q) => (
        <div className="row stack" key={`q-${q.user_id}-${q.title}`}>
          <label>
            {q.display_name}　{q.title}
          </label>
          <span className="badge warn">
            自動提出{q.status === 'stopped' ? 'を停止' : 'の結果が未確認'}（{formatFull(q.created_at)}）
          </span>
        </div>
      ))}
    </div>
  )
}

export function BackupCard({ health }: { health: AdminHealth }) {
  return (
    <div className="card">
      <CardTitle>バックアップと保存</CardTitle>
      <div className="row">
        <label>GitHubに届いた日時</label>
        <span>{health.backup_last_ok_at ? formatFull(health.backup_last_ok_at) : 'まだ記録がありません'}</span>
      </div>
      <div className="row">
        <label>授業資料も含めた日時</label>
        <span>{health.backup_full_ok_at ? formatFull(health.backup_full_ok_at) : 'まだ記録がありません'}</span>
      </div>
      <div className="row">
        <label>授業資料の保存量</label>
        <span>
          {gb(health.materials_bytes)} / {gb(health.materials_max_bytes)}
        </span>
      </div>
    </div>
  )
}
