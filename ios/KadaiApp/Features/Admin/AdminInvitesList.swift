import KadaiCore
import SwiftUI
import UIKit

/// 招待コード：期限と人数を決めて発行し、コピー・送る・無効化
struct AdminInvitesList: View {
    @EnvironmentObject private var model: AppModel
    @State private var invites: [AdminInvite]?
    @State private var error: String?
    @State private var days = 14
    @State private var uses = 5
    @State private var busy = false
    @State private var showsUnusable = false
    @State private var revoking: AdminInvite?

    var body: some View {
        AdminList(ready: invites != nil, error: error, reload: load) {
            Section {
                Picker("期限", selection: $days) {
                    Text("7日間").tag(7)
                    Text("14日間").tag(14)
                    Text("30日間").tag(30)
                    Text("期限なし").tag(0)
                }
                Picker("使える人数", selection: $uses) {
                    Text("1人まで").tag(1)
                    Text("5人まで").tag(5)
                    Text("10人まで").tag(10)
                    Text("上限なし").tag(0)
                }
                Button("新しい招待コードを発行") { Task { await create() } }.disabled(busy)
            }
            .kadaiRow()

            let now = Date()
            let usable = (invites ?? []).filter { $0.isUsable(now: now) }
            let unusable = (invites ?? []).filter { !$0.isUsable(now: now) }
            Section {
                if usable.isEmpty { Text("使えるコードはありません。").font(.footnote).foregroundStyle(Theme.muted) }
                ForEach(usable) { invite in
                    VStack(alignment: .leading, spacing: 6) {
                        Text(invite.code).font(.title3.monospaced().weight(.bold)).textSelection(.enabled)
                        Text(detail(invite)).font(.footnote).foregroundStyle(Theme.muted)
                        HStack(spacing: 8) {
                            Button("コピー") { UIPasteboard.general.string = invite.code }
                            ShareLink("送る", item: "課題リマインダーの招待コード：\(invite.code)\(model.services.session.serverURL.map { "\n\($0.absoluteString)" } ?? "")")
                            Spacer()
                            Button("無効化", role: .destructive) { revoking = invite }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                    }
                }
            } header: {
                SectionTitle("使えるコード")
            }
            .kadaiRow()

            if !unusable.isEmpty {
                Section {
                    Button(showsUnusable ? "使えないコードを隠す" : "使えないコードを出す（\(unusable.count)件）") { showsUnusable.toggle() }
                    if showsUnusable {
                        ForEach(unusable) { invite in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(invite.code).font(.body.monospaced()).strikethrough(invite.revoked)
                                Text(detail(invite)).font(.footnote).foregroundStyle(Theme.muted)
                            }
                        }
                    }
                }
                .kadaiRow()
            }
        }
        .alert("このコードを無効にしますか？", isPresented: Binding(get: { revoking != nil }, set: { if !$0 { revoking = nil } }), presenting: revoking) { invite in
            Button("無効にする", role: .destructive) { Task { await revoke(invite) } }
            Button("やめる", role: .cancel) {}
        } message: { invite in
            Text(invite.code)
        }
    }

    private func detail(_ i: AdminInvite) -> String {
        let limit = i.maxUses.map { " / \($0)" } ?? ""
        return "期限 \(i.expiresAt.map(JSTFormat.full) ?? "なし")・使用 \(i.usedCount)\(limit)"
    }

    private func load() async {
        guard let api = model.services.api() else { return }
        do {
            invites = try await api.adminInvites()
            error = nil
        } catch {
            self.error = model.message(for: error)
        }
    }

    private func create() async {
        guard let api = model.services.api() else { return }
        busy = true
        defer { busy = false }
        do {
            _ = try await api.adminCreateInvite(expiresInDays: days == 0 ? nil : days, maxUses: uses == 0 ? nil : uses)
            await load()
        } catch {
            self.error = model.message(for: error)
        }
    }

    private func revoke(_ invite: AdminInvite) async {
        guard let api = model.services.api() else { return }
        do {
            try await api.adminRevokeInvite(code: invite.code)
            await load()
        } catch {
            self.error = model.message(for: error)
        }
    }
}
