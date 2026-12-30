import KadaiCore
import SwiftUI
import UIKit

/// メンバー：通知と連携の状態、コースの代理変更、ログイン用コード、削除
struct AdminUsersList: View {
    @EnvironmentObject private var model: AppModel
    @State private var users: [AdminUser]?
    @State private var courses: [AdminCourse] = []
    @State private var profiles: [AdminCanvasProfile]?
    @State private var logs: [AdminViewLog]?
    @State private var error: String?
    @State private var loadingProfiles = false
    @State private var filter: Filter = .all

    private enum Filter: CaseIterable {
        case all, attention, web

        var label: String {
            switch self {
            case .all: "すべて"
            case .attention: "要対応"
            case .web: "アプリ未移行"
            }
        }

        func includes(_ user: AdminUser) -> Bool {
            switch self {
            case .all: true
            case .attention: user.needsAttention
            case .web: user.isWebOnly
            }
        }
    }

    var body: some View {
        AdminList(ready: users != nil, error: error, reload: load) {
            Section {
                Picker("絞り込み", selection: $filter) {
                    ForEach(Filter.allCases, id: \.self) { f in
                        Text("\(f.label) \((users ?? []).filter(f.includes).count)").tag(f)
                    }
                }
                .pickerStyle(.segmented)
                .listRowBackground(Color.clear)
            }

            ForEach((users ?? []).filter(filter.includes)) { user in
                NavigationLink {
                    AdminUserDetail(user: user, courses: courses) { Task { await load() } }
                } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(user.displayName + (user.isAdmin ? "（運用者）" : "")).font(.body.weight(.semibold))
                        Text((user.devices ?? []).isEmpty ? "ログイン中の端末なし" : (user.devices ?? []).map(\.kind).joined(separator: "・"))
                            .font(.footnote)
                            .foregroundStyle(Theme.muted)
                        ForEach(user.problems ?? [], id: \.self) { TagLabel($0, .red) }
                    }
                }
                .kadaiRow()
            }

            Section {
                Button(loadingProfiles ? "確認中…" : "連携済み全員の学籍番号一覧を出す") { Task { await loadProfiles() } }
                    .disabled(loadingProfiles)
                ForEach(profiles ?? []) { p in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(p.displayName).font(.subheadline.weight(.semibold))
                        Text(p.error ?? "\(p.studentId ?? "（未設定）")　\(p.email ?? "（未設定）")")
                            .font(.footnote)
                            .foregroundStyle(Theme.muted)
                            .textSelection(.enabled)
                    }
                }
                Button("メンバーの情報を見た記録を出す") { Task { await loadLogs() } }
                if let logs, logs.isEmpty { Text("まだありません。").font(.footnote).foregroundStyle(Theme.muted) }
                ForEach(logs ?? []) { l in
                    Text("\(JSTFormat.full(l.createdAt))　\(l.targetName)　\(l.kind == "login_code" ? "ログイン用コードの発行" : "学籍番号・メールなどの確認")")
                        .font(.footnote)
                        .foregroundStyle(Theme.muted)
                }
            }
            .kadaiRow()
        }
    }

    private func load() async {
        guard let api = model.services.api() else { return }
        do {
            users = try await api.adminUsers()
            courses = try await api.adminCourses()
            error = nil
        } catch {
            self.error = model.message(for: error)
        }
    }

    private func loadProfiles() async {
        guard let api = model.services.api() else { return }
        loadingProfiles = true
        defer { loadingProfiles = false }
        do { profiles = try await api.adminCanvasProfiles() } catch { self.error = model.message(for: error) }
    }

    private func loadLogs() async {
        guard let api = model.services.api() else { return }
        do { logs = try await api.adminViewLogs() } catch { self.error = model.message(for: error) }
    }
}

private struct AdminUserDetail: View {
    @State var user: AdminUser
    let courses: [AdminCourse]
    let changed: () -> Void
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var profile: AdminCanvasProfile?
    @State private var code: DeviceCodeInfo?
    @State private var error: String?
    @State private var busy = false
    @State private var asksDelete = false

    var body: some View {
        List {
            if let error {
                Section { Text(error).font(.footnote).foregroundStyle(Theme.dangerRed) }.kadaiRow()
            }
            if let devices = user.devices, !devices.isEmpty {
                Section {
                    ForEach(devices) { d in
                        AdminRow(d.kind + (d.appVersion.map { " \($0)" } ?? ""), JSTFormat.full(d.lastSeenAt))
                    }
                } header: {
                    SectionTitle("使っている端末（最後に使った日時）")
                }
                .kadaiRow()
            }

            Section {
                AdminRow("登録", JSTFormat.full(user.createdAt))
                AdminRow("通知の送り先", user.pushCount == 0 ? "なし" : "\(user.pushCount)件", isError: user.pushCount == 0)
                AdminRow("最後に通知が届いた", user.lastPushAt.map(JSTFormat.full) ?? "まだ")
                AdminRow("最後に開いた", user.lastSeenAt.map(JSTFormat.full) ?? "—")
                AdminRow("Canvas連携", canvasText, isError: user.canvasStatus == "invalid")
                if user.canvasStatus != nil {
                    let fails = user.syncFailCount ?? 0
                    AdminRow("課題の取得", (user.syncLastAt.map(JSTFormat.full) ?? "まだ") + (fails > 0 ? "（\(fails)回続けて失敗）" : ""), isError: fails > 0)
                    if fails > 0, let e = user.syncError { Text(e).font(.footnote).foregroundStyle(Theme.muted) }
                    Text(user.extendText).font(.footnote).foregroundStyle(Theme.muted)
                }
            }
            .kadaiRow()

            if user.canvasLinked {
                Section {
                    Button("Canvas上の学籍番号・メールを確認") { Task { await run { profile = try await $0.adminCanvasProfile(userId: user.id) } } }
                    if let profile {
                        AdminRow("学籍番号", profile.studentId ?? "（未設定）")
                        AdminRow("ログインID", profile.loginId ?? "（未設定）")
                        AdminRow("メール", profile.email ?? "（未設定）")
                    }
                } footer: {
                    Text("確認したことは記録に残ります。")
                }
                .kadaiRow()
            }

            Section {
                Button("ログイン用コードを発行") { Task { await run { code = try await $0.adminDeviceCode(userId: user.id) } } }
                if let code {
                    Text(code.code).font(.title2.monospaced().weight(.bold)).textSelection(.enabled)
                    ShareLink(item: shareText(code)) { Label("本人に送る", systemImage: "square.and.arrow.up") }
                    Button("コードをコピー") { UIPasteboard.general.string = code.code }
                }
            } footer: {
                Text("ログインが外れた時・機種変更の時に使います。24時間・1回だけ使えます。")
            }
            .kadaiRow()

            Section {
                ForEach(courses.filter(\.isActive)) { c in
                    Toggle(c.shownName, isOn: Binding(
                        get: { user.courseIds.contains(c.id) },
                        set: { on in Task { await setCourse(c.id, on: on) } }
                    ))
                }
            } header: {
                SectionTitle("選択コース")
            }
            .kadaiRow()

            if !user.isAdmin {
                Section {
                    Toggle("教科書の閲覧を許可", isOn: Binding(
                        get: { user.textbookAllowed == true },
                        set: { allowed in
                            if model.services.isDemo {
                                user.textbookAllowed = allowed
                                return
                            }
                            Task {
                                await run { api in
                                    let result = try await api.adminSetTextbookAccess(userId: user.id, allowed: allowed)
                                    user.textbookAllowed = result
                                    changed()
                                }
                            }
                        }
                    ))
                }
                .kadaiRow()

                Section {
                    Button("登録を削除", role: .destructive) { asksDelete = true }
                }
                .kadaiRow()
            }
        }
        .kadaiList()
        .tint(Theme.accent)
        .disabled(busy)
        .navigationTitle(user.displayName)
        .navigationBarTitleDisplayMode(.inline)
        .alert("\(user.displayName) の登録を削除し、連携中のCanvasアカウントの再登録をブロックしますか？", isPresented: $asksDelete) {
            Button("削除する（元に戻せません）", role: .destructive) { Task { await delete() } }
            Button("やめる", role: .cancel) {}
        }
    }

    private var canvasText: String {
        switch user.canvasStatus {
        case "ok": return user.canvasExpiresAt.map { "有効（期限 \(JSTFormat.full($0))）" } ?? "有効"
        case "invalid": return "切れています"
        default: return "なし"
        }
    }

    private func shareText(_ code: DeviceCodeInfo) -> String {
        "Strokelyのログイン用コード：\(code.code)\n\(JSTFormat.full(code.expiresAt)) まで・1回だけ使えます。登録画面の「コードでログイン」（Web 版は「端末を追加する」）に入れてください。"
    }

    private func run(_ work: (URLSessionKadaiAPI) async throws -> Void) async {
        guard let api = model.services.api(), !busy else { return }
        busy = true
        defer { busy = false }
        do {
            try await work(api)
            error = nil
        } catch {
            self.error = model.message(for: error)
        }
    }

    private func setCourse(_ id: Int, on: Bool) async {
        var ids = user.courseIds.filter { $0 != id }
        if on { ids.append(id) }
        await run {
            user = try await $0.adminPutUserCourses(userId: user.id, courseIds: ids)
            changed()
        }
    }

    private func delete() async {
        await run {
            try await $0.adminDeleteUser(id: user.id)
            changed()
            dismiss()
        }
    }
}
