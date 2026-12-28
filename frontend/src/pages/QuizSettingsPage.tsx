import type { Me } from './../api'
import { QuizBetaNotice } from '../quiz/QuizFacts'
import { CardTitle, PageHeader, SwitchRow } from '../ui'
import { useSaver } from './settingsShared'

const consentPatch = (provide: boolean) => ({ quiz_data_consent: provide, quiz_consent_version: 1 })
const collection = '提供すると、サーバーがCanvasから過去の分を含む提出済みの回答と採点結果を取得し、アカウントに紐づけて保存します。提供しない場合は、過去の分も含めて共有のための取得・利用を停止します。保存済みのデータは削除されません。'
const publishNote = '同じコースでCanvasと連携した人に、回答と得点を表示名つきで見せます。回答ごとの人数や割合も分かります。'
const reuseNote = '採点済みの正答を、ほかの受講者の正答表示・一括入力・自動提出に使います。正答がない場合は、多数派の回答も一括入力の候補に使います。提供者名は候補に表示しません。'

export function QuizConsent({ onChange }: { onChange: (me: Me) => void }) {
  const { busy, patch, toast } = useSaver(onChange)
  return (
    <>
      <h1>小テストの回答を提供しますか？</h1>
      <div className="card">
        <CardTitle>回答の共有と再利用</CardTitle>
        <p>{publishNote}</p>
        <p>{reuseNote}</p>
      </div>
      <div className="card">
        <CardTitle>データの取り扱い</CardTitle>
        <p>{collection}</p>
        <p>提供しなくてもアプリを利用できます。あとからメニューの「小テスト」で変更できます。</p>
        <button className="wide" disabled={busy} onClick={() => void patch(consentPatch(true))}>提供する</button>
        <button className="wide" disabled={busy} onClick={() => void patch(consentPatch(false))}>提供しない</button>
      </div>
      {toast}
    </>
  )
}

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

      {(me.quiz_consent_available || me.quiz_data_consent) && (
        <div className="card" id="quiz-share-card">
          <CardTitle>回答の提供</CardTitle>
          <SwitchRow id="quiz-share" label="回答と得点の掲載・回答の再利用を許可する"
            checked={!!me.quiz_data_consent} disabled={busy}
            onChange={(on) => void patch(consentPatch(on))} />
          <p className="muted">{publishNote}</p>
          <p className="muted">{reuseNote}</p>
          <p className="muted">{collection}</p>
        </div>
      )}
    </>
  )
}
