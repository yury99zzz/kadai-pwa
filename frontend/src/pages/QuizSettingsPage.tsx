import type { Me } from './../api'
import { QuizBetaNotice } from '../quiz/QuizFacts'
import { CardTitle, PageHeader, SwitchRow } from '../ui'
import { useSaver } from './settingsShared'

// 設定「小テスト」。自動提出と「みんなの回答」。Canvas連携の画面の中では見つけにくかったので分けた
export default function QuizSettingsPage({ me, onChange }: { me: Me; onChange: (me: Me) => void }) {
  const { busy, patch, toast } = useSaver(onChange)
  return (
    <>
      <PageHeader title="小テスト（β版）" back={{ to: '/menu', label: 'メニュー' }} />
      <QuizBetaNotice />
      {toast}

      <div className="card">
        <CardTitle>自動提出</CardTitle>
        <SwitchRow
          id="quiz-auto"
          label="全問正解を確認したら自動で受験・提出する"
          checked={!!me.quiz_auto_submit}
          disabled={busy || (!me.quiz_auto_available && !me.quiz_auto_submit)}
          onChange={(enabled) => {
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
        {!me.quiz_auto_available && <p>今は、このアカウントでは使えません（Canvas連携が必要です）。</p>}
        <p className="muted">
          アプリを閉じていても、サーバーが未受験の New Quizzes を始めます。提出するのは、採点済みの共有正答と全問が一致した時だけです。満点は保証されません。
        </p>
        <p className="muted">
          締切なし・時間制限あり・ミュート中のテストは対象外です。途中で止まった時は、Canvasで確認してください。
        </p>
      </div>

      {me.quiz_share_available && (
        <div className="card" id="quiz-share-card">
          <CardTitle>みんなの回答</CardTitle>
          <SwitchRow
            id="quiz-share"
            label="自分の回答と得点を、表示名つきで見せる"
            checked={!!me.quiz_share_answers}
            disabled={busy}
            onChange={(on) => void patch({ quiz_share_answers: on })}
          />
          <p className="muted">
            見られるのは、Canvasと連携している、同じコースの人です。オフにすると、集計にも一覧にも出ません。
          </p>
        </div>
      )}
    </>
  )
}
