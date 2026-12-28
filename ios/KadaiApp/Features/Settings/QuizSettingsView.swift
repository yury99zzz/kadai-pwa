import KadaiCore
import SwiftUI

struct QuizSettingsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var confirmingAuto = false
    @State private var pending: MePatch?
    @State private var saveFailed = false

    var body: some View {
        List {
            Section {
                QuizBetaNotice()
            }
            .kadaiRow()

            if saveFailed {
                Section {
                    Text("小テストの設定を保存できませんでした。通信状態を確認してください。")
                        .font(.footnote).foregroundStyle(Theme.dangerRed)
                }
                .kadaiRow()
            }

            Section {
                if let me = model.me, let enabled = me.quizAutoSubmit {
                    Toggle("全問の正解を確認して自動提出する", isOn: Binding(
                        get: { pending?.quizAutoSubmit ?? enabled },
                        set: { on in
                            if on { confirmingAuto = true }
                            else { save(MePatch(quizAutoSubmit: false)) }
                        }
                    ))
                    .disabled(pending != nil || !me.canChangeQuizAutoSubmit)
                    if me.quizAutoAvailable != true {
                        Text("現在、このアカウントでは自動提出は動作しません。")
                            .font(.footnote).foregroundStyle(Theme.muted)
                    }
                } else {
                    Text("自動提出の設定を取得できません。同期後にもう一度確認してください。")
                        .font(.footnote).foregroundStyle(Theme.muted)
                }
            } header: {
                SectionTitle("自動提出")
            } footer: {
                VStack(alignment: .leading, spacing: 8) {
                    Text("アプリを閉じていても、サーバーが未受験の New Quizzes を開始します。採点済みの共有正答と全問が一致した場合だけ提出します。満点は保証されません。")
                    Text("締切のないテスト、時間制限のあるテスト、ミュート中のテストは対象外です。途中で止まった場合は Canvas で確認してください。")
                }
            }
            .kadaiRow()

            if model.me?.quizShareAvailable == true, let shared = model.me?.quizShareAnswers {
                Section {
                    Toggle("自分の回答と得点を表示名つきで見せる", isOn: Binding(
                        get: { pending?.quizShareAnswers ?? shared },
                        set: { save(MePatch(quizShareAnswers: $0)) }
                    ))
                    .disabled(pending != nil)
                } header: {
                    SectionTitle("みんなの回答")
                } footer: {
                    Text("見られるのは、Canvas と連携している同じコースの人です。オフにすると、集計にも一覧にも表示されません。")
                }
                .kadaiRow()
            }
        }
        .kadaiList()
        .tint(Theme.accent)
        .navigationTitle("小テスト（β版）")
        .navigationBarTitleDisplayMode(.inline)
        .alert("自動受験・提出をオンにしますか？", isPresented: $confirmingAuto) {
            Button("キャンセル", role: .cancel) {}
            Button("オンにする", role: .destructive) {
                guard model.me?.quizAutoAvailable == true else { return }
                save(MePatch(quizAutoSubmit: true))
            }
        } message: {
            Text("選択中の全コースで、現在公開中のものも含めて未受験の小テストを自動で開始します。提出は取り消せません。途中で停止しても受験回数を消費する場合があります。")
        }
    }

    private func save(_ patch: MePatch) {
        guard pending == nil else { return }
        pending = patch
        saveFailed = false
        Task {
            let saved = await model.updateMe(patch)
            pending = nil
            saveFailed = !saved
        }
    }
}
