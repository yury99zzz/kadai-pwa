import KadaiCore
import SwiftUI

/// 設定「アカウント」。表示名の変更・ほかの端末・登録の削除は、まだ Web 版で行う。
struct AccountSettingsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var confirmLogout = false

    var body: some View {
        List {
            Section {
                if let me = model.me { LabeledContent("表示名", value: me.displayName) }
                if let url = model.services.session.serverURL { LabeledContent("サーバー", value: url.host ?? url.absoluteString) }
                if let at = model.lastSyncedAt {
                    let p = JSTFormat.dueParts(at)
                    LabeledContent("最終同期", value: "\(p.date) \(p.time)")
                }
                if model.pendingCount > 0 {
                    LabeledContent("未送信の操作", value: "\(model.pendingCount)件")
                }
            } header: {
                SectionTitle("この端末の登録")
            }
            .kadaiRow()

            if let url = model.services.session.serverURL?.appendingPathComponent("settings/account") {
                Section {
                    Link("Web 版のアカウントの設定を開く", destination: url)
                } footer: {
                    Text("表示名の変更、ほかの端末のログアウト、登録の削除は、Web 版でできます。")
                }
                .kadaiRow()
            }

            Section {
                Button("この端末からログアウト", role: .destructive) { confirmLogout = true }
            }
            .kadaiRow()
        }
        .kadaiList()
        .navigationTitle("アカウント")
        .navigationBarTitleDisplayMode(.inline)
        .confirmationDialog("ログアウトしますか？", isPresented: $confirmLogout, titleVisibility: .visible) {
            Button("ログアウト", role: .destructive) { model.logout() }
        } message: {
            Text("この端末の通知予約を消します。再ログインするまで通知は届きません。")
        }
    }
}
