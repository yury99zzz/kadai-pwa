import SwiftUI
import KadaiCore

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var mode: NotifMode = DeviceSettings.notifMode
    @State private var confirmLogout = false
    @State private var confirmClearPinned = false
    @State private var cachedCount = 0
    @State private var cachedBytes: Int64 = 0
    @State private var cacheNotice: String?
    @State private var lastDeepLink = SharedStorage.shared.getString(forKey: SharedStorage.Keys.lastDeepLink) ?? "未受信"
    @State private var lastNotifAction = SharedStorage.shared.getString(forKey: SharedStorage.Keys.lastNotificationAction) ?? "未実行"

    var body: some View {
        List {
            Section("アカウント") {
                if let me = model.me { LabeledContent("表示名", value: me.displayName) }
                if let url = model.services.session.serverURL { LabeledContent("サーバー", value: url.host ?? url.absoluteString) }
                if let at = model.lastSyncedAt {
                    let p = JSTFormat.dueParts(at)
                    LabeledContent("最終同期", value: "\(p.date) \(p.time)")
                }
                if model.pendingCount > 0 {
                    LabeledContent("未送信の操作", value: "\(model.pendingCount)件")
                }
            }

            Section {
                Picker("通知のしかた", selection: $mode) {
                    Text("Bark と端末の通知（おすすめ）").tag(NotifMode.hybrid)
                    Text("Bark を中心に").tag(NotifMode.barkAll)
                    Text("端末の通知だけ").tag(NotifMode.localOnly)
                }
                .pickerStyle(.inline)
                .labelsHidden()
                NavigationLink("Bark の連携") { BarkPairingView() }
            } header: {
                Text("通知")
            } footer: {
                Text("Bark が届かない圏外でも、端末のローカル通知が締切を知らせます。Bark を中心にすると、端末の通知は圏外時の安全網だけになります。")
            }

            #if DEBUG
            Section("診断") {
                NavigationLink("実機プロトタイプ検証") {
                    PrototypeCheckView(lastDeepLink: $lastDeepLink, lastNotifAction: $lastNotifAction)
                }
            }
            #endif

            Section {
                LabeledContent("保存済みファイル", value: cachedCount == 0 ? "なし" : "\(cachedCount)件（\(TextbookAnswerHelper.formatByteSize(cachedBytes))）")
                Button("一時キャッシュを消去") {
                    try? model.services.materialCache.clearAll(keepPinned: true)
                    refreshCacheStats()
                    cacheNotice = "ピン留め以外のキャッシュを消去しました"
                }
                .disabled(cachedCount == 0)

                if cachedCount > 0 {
                    Button("保存済みファイルをすべて消去", role: .destructive) {
                        confirmClearPinned = true
                    }
                }
                if let cacheNotice {
                    Text(cacheNotice)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            } header: {
                Text("オフライン保存")
            } footer: {
                Text("教科書や資料でピン留めしたファイルは、一時キャッシュ消去でも残ります。")
            }

            Section {
                Button("ログアウト", role: .destructive) { confirmLogout = true }
            }
        }
        .navigationTitle("設定")
        .onAppear { refreshCacheStats() }
        .confirmationDialog("保存済みファイルをすべて消去しますか？", isPresented: $confirmClearPinned, titleVisibility: .visible) {
            Button("すべて消去", role: .destructive) {
                try? model.services.materialCache.clearAll(keepPinned: false)
                refreshCacheStats()
                cacheNotice = "保存済みファイルをすべて消去しました"
            }
        } message: {
            Text("ピン留めした教科書や解答も端末から削除されます（再度開くと再ダウンロードできます）。")
        }
        .onChange(of: mode) { _, new in
            DeviceSettings.notifMode = new
            Task {
                // 端末のローカル通知を新しいモードで組み直し、サーバーの端末設定にも伝える
                await NotificationScheduler.reschedule(assignments: model.assignments, db: model.services.db)
                _ = try? await model.services.api()?.updateDevice(DeviceUpdate(notifMode: new))
            }
        }
        .confirmationDialog("ログアウトしますか？", isPresented: $confirmLogout, titleVisibility: .visible) {
            Button("ログアウト", role: .destructive) { model.logout() }
        } message: {
            Text("この端末の通知予約を消します。再ログインするまで通知は届きません。")
        }
    }

    private func refreshCacheStats() {
        let entries = model.services.materialCache.allEntries()
        cachedCount = entries.count
        cachedBytes = entries.reduce(0) { $0 + $1.byteSize }
    }
}
