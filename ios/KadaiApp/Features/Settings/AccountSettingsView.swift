import KadaiCore
import SwiftUI
import UIKit

/// 設定「アカウント」。表示名・ログインしている端末・端末の追加・登録の削除
struct AccountSettingsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var name = ""
    @State private var sessions: [DeviceSession]?
    @State private var deviceCode: DeviceCodeInfo?
    @State private var busy = false
    @State private var errorText: String?
    /// 失敗の文は、押したボタンのある区切りに出す（画面の上に出すと、下のボタンからは見えない）
    @State private var errorPlace = Place.sessions
    @State private var notice: String?
    @State private var confirmLogout = false
    @State private var confirmOfflineLogout = false
    @State private var confirmDelete = false
    @State private var target: DeviceSession?

    private enum Place { case name, sessions, code, account }

    private var trimmedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    private var logoutMessage: String {
        let text = "この端末の通知予約と、保存した資料・学生番号を消します。もう一度使うには、ほかの端末か運用者に発行してもらうコードが必要です。"
        if model.pendingCount == 0 { return text }
        return "まだ送れていない操作\(model.pendingCount)件（提出済み・ミュートなど）も消えます。" + text
    }

    var body: some View {
        List {
            Section { Link("プライバシーポリシー", destination: AppServices.defaultServerURL.appendingPathComponent("privacy.html")) }
            if let notice {
                Section { Text(notice).font(.footnote) }.kadaiRow()
            }

            Section {
                TextField("表示名", text: $name)
                Button("表示名を保存") { Task { await saveName() } }
                    .disabled(busy || trimmedName.isEmpty || LoginRules.isDisplayNameTooLong(name) || trimmedName == model.me?.displayName)
            } header: {
                SectionTitle("表示名")
            } footer: {
                if LoginRules.isDisplayNameTooLong(name) {
                    Text("表示名は\(LoginRules.displayNameMax)文字までです。").foregroundStyle(Theme.dangerRed)
                } else {
                    errorLine(.name)
                }
            }
            .kadaiRow()

            Section {
                if let sessions {
                    ForEach(sessions) { s in deviceRow(s) }
                } else {
                    ProgressView()
                }
            } header: {
                SectionTitle("ログインしている端末")
            } footer: {
                VStack(alignment: .leading, spacing: 4) {
                    errorLine(.sessions)
                    Text("失くした端末や使わなくなった端末は、ここからログアウトさせられます。")
                }
            }
            .kadaiRow()

            Section {
                Button { Task { await issueCode() } } label: {
                    Label("端末を追加するコードを発行", systemImage: "plus.circle")
                }
                .disabled(busy)
                if let deviceCode {
                    VStack(spacing: 4) {
                        Text(deviceCode.code)
                            .font(.system(.title2, design: .monospaced).weight(.bold))
                            .textSelection(.enabled)
                        Text("10分だけ使えます。別の端末のログイン画面で「コードでログイン」（Web 版は「端末を追加する」）を選んで入力してください。")
                            .font(.footnote)
                            .foregroundStyle(Theme.muted)
                    }
                    .frame(maxWidth: .infinity)
                }
            } header: {
                SectionTitle("別の端末でも使う")
            } footer: {
                errorLine(.code)
            }
            .kadaiRow()

            Section {
                if let url = model.services.session.serverURL { LabeledContent("サーバー", value: url.host ?? url.absoluteString) }
                if let at = model.lastSyncedAt { LabeledContent("最終同期", value: JSTFormat.full(at)) }
                if model.pendingCount > 0 { LabeledContent("未送信の操作", value: "\(model.pendingCount)件") }
                Button("この端末からログアウト", role: .destructive) { confirmLogout = true }.disabled(busy)
            } header: {
                SectionTitle("この端末の登録")
            }
            .kadaiRow()

            Section {
                Button(role: .destructive) { confirmDelete = true } label: { Label("登録を削除する", systemImage: "trash") }
                    .disabled(busy)
            } header: {
                SectionTitle("登録の削除")
            } footer: {
                VStack(alignment: .leading, spacing: 4) {
                    errorLine(.account)
                    Text("自分のデータ（表示名、受講しているコース、提出済み・ミュート、小テストの回答、通知の送り先、Canvas連携のトークン）をすべて消します。")
                }
            }
            .kadaiRow()
        }
        .kadaiList()
        .navigationTitle("アカウント")
        .navigationBarTitleDisplayMode(.inline)
        .task {
            name = model.me?.displayName ?? ""
            await loadSessions()
        }
        .alert("ログアウトしますか？", isPresented: $confirmLogout) {
            Button("ログアウト", role: .destructive) { Task { await logoutHere() } }
            Button("やめる", role: .cancel) {}
        } message: {
            Text(logoutMessage + " この端末に取り込んだ教科書も削除されます。")
        }
        .alert("サーバーに届きませんでした", isPresented: $confirmOfflineLogout) {
            Button("この端末だけログアウト", role: .destructive) { model.logout() }
            Button("やめる", role: .cancel) {}
        } message: {
            Text("このままログアウトすると、サーバーからの通知はこの端末に届き続けます。電波の良い所でやり直すか、ほかの端末の「アカウント」からこの端末をログアウトさせてください。")
        }
        .alert(
            "ログアウトさせますか？",
            isPresented: Binding(get: { target != nil }, set: { if !$0 { target = nil } }),
            presenting: target
        ) { s in
            Button("ログアウトさせる", role: .destructive) { Task { await remove(s) } }
            Button("やめる", role: .cancel) {}
        } message: { s in
            Text("「\(s.device)」をログアウトさせます。その端末への通知も止まります。")
        }
        .alert("登録を削除しますか？", isPresented: $confirmDelete) {
            Button("削除する", role: .destructive) { Task { await deleteAccount() } }
            Button("やめる", role: .cancel) {}
        } message: {
            Text("登録と通知の設定をすべて削除します。元には戻せません。")
        }
    }

    private func deviceRow(_ s: DeviceSession) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(s.device).font(.subheadline.weight(.semibold))
                    if s.isCurrent { TagLabel("この端末", .blue) }
                }
                Text("最後に使った日時：\(JSTFormat.full(s.lastSeenAt ?? s.createdAt))")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
            Spacer()
            if !s.isCurrent {
                Button("ログアウト") { target = s }
                    .buttonStyle(.kadaiSecondary)
                    .controlSize(.small)
                    .disabled(busy)
                    .accessibilityLabel("\(s.device)をログアウト")
            }
        }
    }

    @ViewBuilder
    private func errorLine(_ place: Place) -> some View {
        if let errorText, errorPlace == place {
            Text(errorText).foregroundStyle(Theme.dangerRed)
        }
    }

    private func fail(_ text: String, at place: Place) {
        errorText = text
        errorPlace = place
        AccessibilityNotification.Announcement(text).post()
    }

    private func run(at place: Place, _ operation: (URLSessionKadaiAPI) async throws -> Void) async {
        guard let api = model.services.api() else { return }
        busy = true
        errorText = nil
        notice = nil
        defer { busy = false }
        do {
            try await operation(api)
        } catch {
            fail(model.message(for: error), at: place)
        }
    }

    private func loadSessions() async {
        guard let api = model.services.api() else { return }
        do {
            sessions = try await api.fetchSessions()
        } catch {
            if Task.isCancelled { return }
            sessions = []
            fail(model.message(for: error), at: .sessions)
        }
    }

    private func saveName() async {
        if await model.updateMe(MePatch(displayName: trimmedName)) {
            name = trimmedName
            notice = "表示名を保存しました。"
            errorText = nil
        } else {
            fail("表示名を保存できませんでした。通信状態を確認してください。", at: .name)
        }
    }

    private func issueCode() async {
        await run(at: .code) { deviceCode = try await $0.createDeviceCode() }
    }

    private func remove(_ s: DeviceSession) async {
        await run(at: .sessions) {
            try await $0.deleteSession(id: s.id)
            notice = "ログアウトさせました。"
        }
        await loadSessions()
    }

    /// サーバー側のログインも終わらせる（この端末への通知が止まる）。通信できなくても端末からは消す
    private func logoutHere() async {
        busy = true
        let reached = await endServerSession()
        busy = false
        // 届かなかった時は、サーバーからの通知が止まらないことを知らせてから消す
        if reached { model.logout() } else { confirmOfflineLogout = true }
    }

    private func endServerSession() async -> Bool {
        guard let api = model.services.api() else { return false }
        do {
            var list = sessions ?? []
            if !list.contains(where: \.isCurrent) { list = try await api.fetchSessions() }
            guard let current = list.first(where: \.isCurrent) else { return false }
            try await api.deleteSession(id: current.id)
            return true
        } catch let e as KadaiAPIError where e == .unauthorized || e == .http(404) {
            return true
        } catch let e as ServerMessage where e.status == 404 {
            // もう終わっている
            return true
        } catch {
            return false
        }
    }

    private func deleteAccount() async {
        await run(at: .account) {
            try await $0.deleteAccount()
            model.logout(deleted: true)
        }
    }
}
