import SwiftUI
import KadaiCore

struct SettingsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var mode: NotifMode = DeviceSettings.notifMode
    /// 保存中だけ使う、変えたあとの設定（返事を待つ間にスイッチが戻って見えないようにする）
    @State private var draft: MeInfo?
    @State private var meError: String?
    @State private var confirmLogout = false
    @State private var confirmClearPinned = false
    @State private var cachedCount = 0
    @State private var cachedBytes: Int64 = 0
    @State private var cacheNotice: String?
    @State private var lastDeepLink = SharedStorage.shared.getString(forKey: SharedStorage.Keys.lastDeepLink) ?? "未受信"
    @State private var lastNotifAction = SharedStorage.shared.getString(forKey: SharedStorage.Keys.lastNotificationAction) ?? "未実行"

    var body: some View {
        List {
            if let meError {
                Section {
                    Text(meError).font(.footnote).foregroundStyle(Theme.dangerRed)
                }
            }

            Section("締切の前の通知") {
                notifyToggle("締切の24時間前", \.notify24h) { MePatch(notify24h: $0) }
                notifyToggle("締切の3時間前", \.notify3h) { MePatch(notify3h: $0) }
                notifyToggle("締切の1時間前", \.notify1h) { MePatch(notify1h: $0) }
            }

            Section {
                notifyToggle("新しい課題が出た時", \.notifyNew) { MePatch(notifyNew: $0) }
                notifyToggle("採点・コメント・再提出の依頼", \.notifyFeedback) { MePatch(notifyFeedback: $0) }
                notifyToggle("カレンダーの予定に入れられた時", \.notifyCalendar) { MePatch(notifyCalendar: $0) }
                notifyToggle("アプリの更新のお知らせ", \.notifyPatch) { MePatch(notifyPatch: $0) }
            } header: {
                Text("そのほかのお知らせ")
            } footer: {
                Text("採点などのお知らせは、Canvasと連携している時だけ届きます。")
            }

            Section {
                hourPicker("開始", \.quietStart) { MePatch(quietStart: $0) }
                hourPicker("終了", \.quietEnd) { MePatch(quietEnd: $0) }
            } header: {
                Text("深夜は通知を止める")
            } footer: {
                Text("止めた分は、終わりの時刻にまとめて届きます。待つと締切に間に合わない通知だけは、すぐ送ります。")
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
                Text("通知の受け取り方")
            } footer: {
                Text("電波がない所でも、締切は端末の通知で知らせます。")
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
                Text("ピン留めしたファイルは、一時キャッシュを消去しても残ります。")
            }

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

    private func notifyToggle(
        _ label: String, _ key: WritableKeyPath<MeInfo, Bool>, _ patch: @escaping (Bool) -> MePatch
    ) -> some View {
        Toggle(label, isOn: Binding(
            get: { (draft ?? model.me)?[keyPath: key] ?? false },
            set: { on in save(patch(on)) { $0[keyPath: key] = on } }
        ))
        .disabled(draft != nil || model.me == nil)
    }

    private func hourPicker(
        _ label: String, _ key: WritableKeyPath<MeInfo, Int>, _ patch: @escaping (Int) -> MePatch
    ) -> some View {
        Picker(label, selection: Binding(
            get: { (draft ?? model.me)?[keyPath: key] ?? 0 },
            set: { hour in save(patch(hour)) { $0[keyPath: key] = hour } }
        )) {
            ForEach(0..<24, id: \.self) { Text("\($0):00").tag($0) }
        }
        .disabled(draft != nil || model.me == nil)
    }

    private func save(_ patch: MePatch, change: (inout MeInfo) -> Void) {
        guard var next = model.me else { return }
        change(&next)
        draft = next
        meError = nil
        Task {
            let ok = await model.updateMe(patch)
            draft = nil
            if !ok { meError = "通知の設定を変更できませんでした。通信状態を確認してください。" }
        }
    }

    private func refreshCacheStats() {
        let entries = model.services.materialCache.allEntries()
        cachedCount = entries.count
        cachedBytes = entries.reduce(0) { $0 + $1.byteSize }
    }
}
