import AppIntents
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
    /// サーバーから見たこの端末の状態（開いた時に確かめる。取れなければ nil）
    @State private var device: IosDeviceInfo?
    @State private var serverPush = DeviceSettings.serverPush
    @AppStorage(DeadlineActivity.autoKey) private var countdownAuto = true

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

            if let me = draft ?? model.me {
                let notices = upcoming(me, now: Date())
                if !notices.isEmpty {
                    Section {
                        ForEach(notices) { notice in
                            NavigationLink {
                                AssignmentDetailView(assignmentId: notice.assignment.id)
                            } label: {
                                HStack(spacing: 16) {
                                    VStack {
                                        Text(notice.time).bold().monospacedDigit()
                                        Text(notice.day).font(.caption)
                                    }
                                    VStack(alignment: .leading) {
                                        Text(notice.assignment.title)
                                        Text(notice.before).font(.caption).foregroundStyle(Theme.muted)
                                    }
                                }
                            }
                        }
                    } header: {
                        SectionTitle(me.pushCount == 0 ? "通知を許可すると、次に届くもの" : "次に届く通知")
                    }
                    .kadaiRow()
                }
            }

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
                Text(otherFooter)
            }
            .kadaiRow()

            if DeadlineActivity.isSupported {
                Section {
                    Toggle("締切の3時間前から出す", isOn: $countdownAuto)
                    // 「ショートカット」の、このアプリの操作の一覧を開く
                    ShortcutsLink()
                } header: {
                    SectionTitle("ロック画面のカウントダウン")
                } footer: {
                    Text("アプリを開いた時に出します。Siri に「Strokelyで締切が近い課題を出す」と頼んでも出せます。開かなくても出すには、「ショートカット」アプリの「オートメーション」で時刻を選び、「締切が近い課題を出す」を追加します。")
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
                    Text("サーバーを中心に").tag(NotifMode.serverAll)
                    Text("端末の通知だけ").tag(NotifMode.localOnly)
                }
                .pickerStyle(.inline)
                .labelsHidden()
                if serverPush {
                    Button(serverTestMessage ?? "サーバーからテスト通知を送る") {
                        Task { await sendServerTest() }
                    }
                }
            } header: {
                SectionTitle("通知の受け取り方")
            } footer: {
                Text(modeFooter)
            }
            .kadaiRow()
        }
        .kadaiList()
        .tint(Theme.accent)
        .navigationTitle("通知")
        .navigationBarTitleDisplayMode(.inline)
        .task {
            await model.refreshNotificationStatus()
            await loadDevice()
        }
        .onChange(of: mode) { _, new in
            guard !model.services.isDemo else { return }
            DeviceSettings.notifMode = new
            // 端末のローカル通知を新しいモードで組み直し、サーバーの端末設定にも伝える
            Task { await model.notificationModeChanged() }
        }
    }

    /// サーバーから何も届かない端末か。確かめられていない時は false
    private var noServerChannel: Bool {
        guard device != nil else { return false }
        return !serverPush
    }

    private var otherFooter: String {
        if noServerChannel {
            return "いまはサーバーからの通知が使えないため、ここのお知らせはこの iPhone に届きません。"
        }
        return "採点などのお知らせは、Canvasと連携している時だけ届きます。"
    }

    private var modeFooter: String {
        if noServerChannel {
            return "いまはサーバーからの通知が使えないため、どれを選んでも、締切の前はこの iPhone の予約で知らせます。"
        }
        switch mode {
        case .hybrid:
            return "締切の前はこの iPhone の予約で、ほかのお知らせはサーバーから知らせます。電波がない所でも締切は知らせます。"
        case .serverAll:
            return "サーバーから知らせます。この iPhone の予約は、電波がない時の控えです。"
        case .localOnly:
            return "締切の前はこの iPhone の予約だけで知らせます。新しい課題や採点などは、サーバーから届きます。"
        }
    }

    @ViewBuilder
    private var serverStatus: some View {
        if serverPush {
            VStack(alignment: .leading, spacing: 2) {
                Text("サーバーからの通知も届きます。").font(.subheadline)
                if let at = device?.lastPushAt {
                    Text("最後に送った日時：\(JSTFormat.full(at))")
                        .font(.footnote)
                        .foregroundStyle(Theme.muted)
                }
            }
        } else if noServerChannel {
            Label("サーバーからの通知は使えていません。締切の前の通知だけが届きます。アプリを開き直すと、もう一度登録します。", systemImage: "exclamationmark.triangle")
                .font(.footnote.weight(.semibold))
        }
    }

    private func loadDevice() async {
        guard let api = model.services.api(), let info = try? await api.fetchDevice() else { return }
        device = info
        serverPush = info.apnsActive ?? false
        if model.services.isDemo { mode = info.notifMode; return }
        if serverPush != DeviceSettings.serverPush {
            DeviceSettings.serverPush = serverPush
            // 端末の予約も、届き方に合わせて組み直す
            await model.notificationModeChanged()
        }
    }

    private func sendServerTest() async {
        if model.services.isDemo { serverTestMessage = "デモでは実際の通知を送りません"; return }
        guard let api = model.services.api() else { return }
        do {
            let sent = try await api.sendTestPush()
            serverTestMessage = sent > 0 ? "送りました。数秒で届きます" : "送れませんでした。アプリを開き直してください"
        } catch {
            serverTestMessage = model.message(for: error)
        }
        await loadDevice()
    }

    @ViewBuilder
    private var thisDevice: some View {
        switch model.notificationsAllowed {
        case .none:
            ProgressView()
        case .some(true):
            HStack(spacing: 8) {
                TagLabel("オン", .blue)
                Text("この iPhone で通知を出せます。").font(.subheadline).foregroundStyle(Theme.muted)
            }
            serverStatus
            Button(testSent ? (model.services.isDemo ? "デモでは通知を送りません" : "テスト通知を送りました") : "テスト通知を送る") { sendTest() }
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
        if model.services.isDemo { testSent = true; return }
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

    private struct Notice: Identifiable {
        let assignment: LocalAssignment
        let at: Date
        let time: String
        let day: String
        let before: String
        var id: String { "\(assignment.id)-\(at.timeIntervalSince1970)" }
    }

    private func upcoming(_ me: MeInfo, now: Date) -> [Notice] {
        let calendar = KadaiDate.jst
        let tomorrow = now.addingTimeInterval(86400)
        var result: [Notice] = []
        let stages = [(24, me.notify24h), (3, me.notify3h), (1, me.notify1h)]
        for a in model.assignments where a.status == .pending {
            guard let due = a.dueAt else { continue }
            var seen = Set<Date>()
            for (hours, enabled) in stages where enabled {
                var at = due.addingTimeInterval(-Double(hours * 3600))
                if QuietHours.isQuiet(at, start: me.quietStart, end: me.quietEnd),
                   !QuietHours.mustSendDuringQuiet(at, dueAt: due, end: me.quietEnd) {
                    at = QuietHours.endAt(at, end: me.quietEnd)
                }
                guard at > now, seen.insert(at).inserted else { continue }
                let minutes = Int((due.timeIntervalSince(at) / 60).rounded())
                let h = minutes >= 60 ? "\(minutes / 60)時間" : ""
                let m = minutes % 60 == 0 ? "" : "\(minutes % 60)分"
                let c = calendar.dateComponents([.month, .day, .hour, .minute], from: at)
                var day = "\(c.month ?? 0)/\(c.day ?? 0)"
                if calendar.isDate(at, inSameDayAs: now) { day = "今日" }
                if calendar.isDate(at, inSameDayAs: tomorrow) { day = "明日" }
                let time = String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
                result.append(Notice(assignment: a, at: at, time: time, day: day, before: "締切の\(h)\(m)前"))
            }
        }
        return Array(result.sorted { $0.at < $1.at }.prefix(3))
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
