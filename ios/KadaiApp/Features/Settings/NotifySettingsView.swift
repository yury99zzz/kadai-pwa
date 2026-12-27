import KadaiCore
import SwiftUI
import UIKit
import UserNotifications

/// 設定「通知」。いちばん上に、この端末に届くかどうかを置く。
struct NotifySettingsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var serverTestMessage: String?
    @State private var mode: NotifMode = DeviceSettings.notifMode
    /// 保存中だけ使う、変えたあとの設定（返事を待つ間にスイッチが戻って見えないようにする）
    @State private var draft: MeInfo?
    @State private var meError: String?
    @State private var testSent = false
    @AppStorage(DeadlineActivity.autoKey) private var countdownAuto = true
    @State private var lastDeepLink = SharedStorage.shared.getString(forKey: SharedStorage.Keys.lastDeepLink) ?? "未受信"
    @State private var lastNotifAction = SharedStorage.shared.getString(forKey: SharedStorage.Keys.lastNotificationAction) ?? "未実行"

    var body: some View {
        List {
            if let meError {
                Section {
                    Text(meError).font(.footnote).foregroundStyle(Theme.dangerRed)
                }
                .kadaiRow()
            }

            Section {
                thisDevice
            } header: {
                SectionTitle("この端末の通知")
            }
            .kadaiRow()

            Section {
                notifyToggle("締切の24時間前", \.notify24h) { MePatch(notify24h: $0) }
                notifyToggle("締切の3時間前", \.notify3h) { MePatch(notify3h: $0) }
                notifyToggle("締切の1時間前", \.notify1h) { MePatch(notify1h: $0) }
            } header: {
                SectionTitle("締切の前")
            }
            .kadaiRow()

            Section {
                notifyToggle("新しい課題が出た時", \.notifyNew) { MePatch(notifyNew: $0) }
                notifyToggle("採点・コメント・再提出の依頼", \.notifyFeedback) { MePatch(notifyFeedback: $0) }
                notifyToggle("カレンダーの予定に入れられた時", \.notifyCalendar) { MePatch(notifyCalendar: $0) }
                notifyToggle("アプリの更新のお知らせ", \.notifyPatch) { MePatch(notifyPatch: $0) }
            } header: {
                SectionTitle("そのほかのお知らせ")
            } footer: {
                Text("採点などのお知らせは、Canvasと連携している時だけ届きます。")
            }
            .kadaiRow()

            if DeadlineActivity.isSupported {
                Section {
                    Toggle("締切の3時間前から出す", isOn: $countdownAuto)
                } header: {
                    SectionTitle("ロック画面のカウントダウン")
                } footer: {
                    Text("アプリを開いた時に出します。「ショートカット」の時刻のオートメーションに「締切が近い課題を出す」を入れると、開かなくても出せます。")
                }
                .kadaiRow()
            }

            Section {
                hourPicker("開始", \.quietStart) { MePatch(quietStart: $0) }
                hourPicker("終了", \.quietEnd) { MePatch(quietEnd: $0) }
            } header: {
                SectionTitle("深夜は通知を止める")
            } footer: {
                Text("止めた分は、終わりの時刻にまとめて届きます。待つと締切に間に合わない通知だけは、すぐ送ります。")
            }
            .kadaiRow()

            Section {
                Picker("通知のしかた", selection: $mode) {
                    Text("サーバーと端末の通知（おすすめ）").tag(NotifMode.hybrid)
                    Text("サーバーを中心に").tag(NotifMode.barkAll)
                    Text("端末の通知だけ").tag(NotifMode.localOnly)
                }
                .pickerStyle(.inline)
                .labelsHidden()
                if DeviceSettings.serverPush {
                    Button(serverTestMessage ?? "サーバーからテスト通知を送る") {
                        Task {
                            do {
                                try await model.services.api()?.sendTestPush()
                                serverTestMessage = "送りました。数秒で届きます"
                            } catch {
                                serverTestMessage = model.message(for: error)
                            }
                        }
                    }
                }
                NavigationLink("Bark の連携") { BarkPairingView() }
            } header: {
                SectionTitle("通知の受け取り方")
            } footer: {
                Text("電波がない所でも、締切は端末の通知で知らせます。")
            }
            .kadaiRow()

            #if DEBUG
            Section {
                NavigationLink("実機プロトタイプ検証") {
                    PrototypeCheckView(lastDeepLink: $lastDeepLink, lastNotifAction: $lastNotifAction)
                }
            } header: {
                SectionTitle("診断")
            }
            .kadaiRow()
            #endif
        }
        .kadaiList()
        .tint(Theme.accent)
        .navigationTitle("通知")
        .navigationBarTitleDisplayMode(.inline)
        .task { await model.refreshNotificationStatus() }
        .onChange(of: mode) { _, new in
            DeviceSettings.notifMode = new
            Task {
                // 端末のローカル通知を新しいモードで組み直し、サーバーの端末設定にも伝える
                await NotificationScheduler.reschedule(assignments: model.assignments, db: model.services.db)
                _ = try? await model.services.api()?.updateDevice(DeviceUpdate(notifMode: new))
            }
        }
    }

    @ViewBuilder
    private var thisDevice: some View {
        switch model.notificationsAllowed {
        case .none:
            ProgressView()
        case .some(true):
            HStack(spacing: 8) {
                TagLabel("オン", .blue)
                Text("この iPhone に通知が届きます。").font(.subheadline).foregroundStyle(Theme.muted)
            }
            Button(testSent ? "テスト通知を送りました" : "テスト通知を送る") { sendTest() }
                .disabled(testSent)
            if let url = URL(string: UIApplication.openNotificationSettingsURLString) {
                Link("この端末の通知の出し方を変える", destination: url)
            }
        case .some(false):
            VStack(alignment: .leading, spacing: 12) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    TagLabel("オフ", .red)
                    Text("この端末には、締切の前のお知らせが届きません。").font(.subheadline).foregroundStyle(Theme.muted)
                }
                Button {
                    Task { await model.allowNotifications() }
                } label: {
                    Label("通知を許可する", systemImage: "bell")
                }
                .buttonStyle(.kadaiPrimary)
            }
            .padding(.vertical, 4)
        }
    }

    /// この端末だけで出す試しの通知（サーバーは使わない）
    private func sendTest() {
        let content = UNMutableNotificationContent()
        content.title = "テスト通知"
        content.body = "この端末に通知が届きます。"
        content.sound = .default
        let trigger = UNTimeIntervalNotificationTrigger(timeInterval: 3, repeats: false)
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "test-local", content: content, trigger: trigger))
        testSent = true
        Task {
            try? await Task.sleep(for: .seconds(6))
            testSent = false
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
}
