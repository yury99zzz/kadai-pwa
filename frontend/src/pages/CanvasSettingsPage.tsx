import type { Me } from './../api'
import { CardTitle, PageHeader } from '../ui'
import CanvasLinkCard from './CanvasLinkCard'
import { useSaver } from './settingsShared'

// 設定「Canvas連携」。連携そのものと、連携している人だけが使う小テストの設定
export default function CanvasSettingsPage({ me, onChange }: { me: Me; onChange: (me: Me) => void }) {
  const { busy, patch, toast } = useSaver(onChange)
  return (
    <>
      <PageHeader title="Canvas連携" back={{ to: '/menu', label: 'メニュー' }} />
      {toast}

      <CanvasLinkCard />

      {me.quiz_share_available && (
        <div className="card" id="quiz-share-card">
          <CardTitle icon="users">小テストの「みんなの回答」</CardTitle>
          <div className="row">
            <input
              id="quiz-share"
              type="checkbox"
              checked={!!me.quiz_share_answers}
              disabled={busy}
              onChange={(e) => void patch({ quiz_share_answers: e.target.checked })}
            />
            <label htmlFor="quiz-share">自分の回答と得点を、表示名つきで見せる</label>
          </div>
          <p className="muted">
            Canvasと連携していて同じコースを受講している人が見られます。オフにすると、集計にも一覧にもあなたの回答は出ません。
          </p>
        </div>
      )}

      <div className="card">
        <CardTitle icon="tasks">小テストの自動提出</CardTitle>
        <div className="row">
          <input
            id="quiz-auto"
            type="checkbox"
            checked={!!me.quiz_auto_submit}
            disabled={busy || (!me.quiz_auto_available && !me.quiz_auto_submit)}
            onChange={(e) => {
              const enabled = e.target.checked
              if (
                enabled &&
                !window.confirm(
                  '選択中の全コースで、現在公開中のものも含めて未受験の小テストを自動開始します。提出は取り消せず、途中で停止しても受験回数を消費する場合があります。有効にしますか？',
                )
              )
                return
              void patch({ quiz_auto_submit: enabled })
            }}
          />
          <label htmlFor="quiz-auto">全問正解を確認したら自動で受験・提出する</label>
        </div>
        <p className="muted">
          Canvas連携が必要です。アプリを閉じていても、サーバーから未受験の New Quizzes を開始します。採点済みの共有正答と全問が一致した場合に提出します。満点は保証されません。
        </p>
        <p className="muted">
          締切未設定、時間制限付き、ミュート中のテストは対象外です。問題の違いや通信エラーで止まった場合は、Canvasで確認してください。
        </p>
        {!me.quiz_auto_available && <p>現在、このアカウントでは自動提出を利用できません。</p>}
      </div>
    </>
  )
}
