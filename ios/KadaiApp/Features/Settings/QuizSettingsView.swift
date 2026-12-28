import KadaiCore
import SwiftUI

private enum SharingInfo {
    static let collection = "提供すると、サーバーが Canvas から過去の分を含む提出済みの回答と採点結果を取得し、アカウントに紐づけて保存します。提供しない場合は、過去の分も含めて共有のための取得・利用を停止します。保存済みのデータは削除されません。"
    static let publish = "同じコースで Canvas と連携した人に、回答と得点を表示名つきで見せます。回答ごとの人数や割合も分かります。"
    static let reuse = "採点済みの正答を、ほかの受講者の正答表示・一括入力・自動提出に使います。正答がない場合は、多数派の回答も一括入力の候補に使います。提供者名は候補に表示しません。"
}

struct QuizConsentView: View {
    @EnvironmentObject private var model: AppModel
    @State private var saving = false
    @State private var failed = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Text("小テストの回答を提供しますか？").font(.headline)
                    Text("同じコースの人が正答を確認し、回答をまとめて入力できるようになります。")
                    Text(SharingInfo.publish)
                    Text(SharingInfo.reuse)
                }
                .kadaiRow()
                Section {
                    Text(SharingInfo.collection)
                    Text("提供しなくてもアプリを利用できます。あとからメニューの「小テスト」で変更できます。")
                } header: { SectionTitle("データの取り扱い") }
                .kadaiRow()
                Section {
                    Button("提供する") { choose(true) }
                    Button("提供しない") { choose(false) }
                    if saving { ProgressView("保存中…") }
                    if failed {
                        Text("保存できませんでした。通信状態を確認してください。")
                            .font(.footnote).foregroundStyle(Theme.dangerRed)
                    }
                }
                .kadaiRow()
            }
            .disabled(saving)
            .kadaiList()
            .tint(Theme.accent)
            .navigationTitle("小テストの回答共有")
            .navigationBarTitleDisplayMode(.inline)
        }
    }

    private func choose(_ yes: Bool) {
        guard !saving else { return }
        saving = true
        failed = false
        let patch = MePatch(quizDataConsent: yes)
        Task {
            let saved = await model.updateMe(patch)
            failed = !saved
            saving = false
        }
    }
}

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

            if let me = model.me, let consent = me.quizDataConsent, me.quizConsentAvailable == true || consent {
                Section {
                    Toggle("回答と得点の掲載・回答の再利用を許可する", isOn: Binding(
                        get: { pending?.quizDataConsent ?? consent },
                        set: { save(MePatch(quizDataConsent: $0)) }
                    ))
                    .disabled(pending != nil)
                } header: {
                    SectionTitle("回答の提供")
                } footer: {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(SharingInfo.publish)
                        Text(SharingInfo.reuse)
                        Text(SharingInfo.collection)
                    }
                }
                .kadaiRow()
            } else if let me = model.me, me.quizConsentAvailable == nil, me.quizShareAvailable == true {
                Section {
                    Toggle("自分の回答と得点を表示名つきで見せる", isOn: Binding(
                        get: { pending?.quizShareAnswers ?? me.quizShareAnswers ?? false },
                        set: { save(MePatch(quizShareAnswers: $0)) }
                    ))
                    .disabled(pending != nil)
                } header: {
                    SectionTitle("みんなの回答")
                } footer: {
                    Text("現在のサーバーでは掲載だけを変更できます。オフでも、採点済みの正答は一括入力や自動提出に使われます。")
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
