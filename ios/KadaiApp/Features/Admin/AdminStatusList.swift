import KadaiCore
import SwiftUI

/// 状況：取得の様子、大学ポータル、学部時間割、通知の試し送り
struct AdminStatusList: View {
    @Binding var usesLock: Bool
    @EnvironmentObject private var model: AppModel
    @State private var status: AdminStatus?
    @State private var health: AdminHealth?
    @State private var portal: AdminPortal?
    @State private var timetable: AdminTimetable?
    @State private var quarters: AdminQuarters?
    @State private var error: String?
    @State private var portalMessage: String?
    @State private var timetableMessage: String?
    @State private var pushMessage: String?
    @State private var busy = false

    var body: some View {
        AdminList(ready: status != nil, error: error, reload: load) {
            if let h = health {
                attentionSection(h)
                submitSection(h)
            }
            if let s = status { statusSections(s) }
            if let p = portal { portalSection(p) }
            if let t = timetable { timetableSection(t) }
            if let h = health { backupSection(h) }
            Section {
                Button("更新のお知らせを自分にだけ試しに送る") { Task { await testPush() } }
                    .disabled(busy)
                if let pushMessage { Text(pushMessage).font(.footnote).foregroundStyle(Theme.muted) }
            } header: {
                SectionTitle("パッチノートの通知")
            } footer: {
                Text("全員への送信は、アプリからはできません（サーバーの .env の PATCH_NOTIFY_ID で行います）。")
            }
            .kadaiRow()
            Section {
                Toggle("開く時に Face ID で確かめる", isOn: $usesLock)
            }
            .kadaiRow()
        }
    }

    private func attentionSection(_ h: AdminHealth) -> some View {
        Section {
            if h.problems.isEmpty && h.attention.isEmpty {
                Text("ありません。").font(.subheadline).foregroundStyle(Theme.muted)
            }
            ForEach(h.problems, id: \.self) { p in
                Text(p).font(.subheadline).foregroundStyle(Theme.dangerRed)
            }
            ForEach(h.attention) { a in
                VStack(alignment: .leading, spacing: 2) {
                    Text(a.displayName).font(.subheadline.weight(.semibold))
                    Text(a.problems.joined(separator: "、")).font(.footnote).foregroundStyle(Theme.muted)
                }
                .accessibilityElement(children: .combine)
            }
        } header: {
            SectionTitle("要対応" + (h.problems.count + h.attention.count > 0 ? " \(h.problems.count + h.attention.count)件" : ""))
        }
        .kadaiRow()
    }

    private func submitSection(_ h: AdminHealth) -> some View {
        Section {
            if h.scheduled.isEmpty && h.quizProblems.isEmpty {
                Text("予約も、止まった自動提出もありません。").font(.subheadline).foregroundStyle(Theme.muted)
            }
            ForEach(Array(h.scheduled.enumerated()), id: \.offset) { _, s in
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(s.displayName)　\(s.title)").font(.subheadline)
                    Text("\(s.statusText)（\(JSTFormat.full(s.submitAt))）")
                        .font(.footnote)
                        .foregroundStyle(s.status == "failed" ? Theme.dangerRed : Theme.muted)
                    if let e = s.error { Text(e).font(.footnote).foregroundStyle(Theme.muted) }
                }
                .accessibilityElement(children: .combine)
            }
            ForEach(Array(h.quizProblems.enumerated()), id: \.offset) { _, q in
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(q.displayName)　\(q.title)").font(.subheadline)
                    Text("\(q.statusText)（\(JSTFormat.full(q.createdAt))）").font(.footnote).foregroundStyle(Theme.dangerRed)
                }
                .accessibilityElement(children: .combine)
            }
        } header: {
            SectionTitle("予約提出・小テスト自動提出")
        }
        .kadaiRow()
    }

    private func backupSection(_ h: AdminHealth) -> some View {
        func gb(_ bytes: Int) -> String { String(format: "%.1fGB", Double(bytes) / 1_073_741_824) }
        return Section {
            AdminRow("GitHubに届いた日時", h.backupLastOkAt.map(JSTFormat.full) ?? "まだ記録がありません")
            AdminRow("授業資料も含めた日時", h.backupFullOkAt.map(JSTFormat.full) ?? "まだ記録がありません")
            AdminRow("授業資料の保存量", "\(gb(h.materialsBytes)) / \(gb(h.materialsMaxBytes))")
        } header: {
            SectionTitle("バックアップと保存")
        }
        .kadaiRow()
    }

    @ViewBuilder
    private func statusSections(_ s: AdminStatus) -> some View {
        if s.tokenInvalid {
            Section {
                Text("Canvas のトークンが無効です。取得が止まっています。.env を差し替えてください。")
                    .font(.subheadline)
                    .foregroundStyle(Theme.dangerRed)
            }
            .kadaiRow()
        }
        if let q = quarters, !q.nextYearEntered, (2...4).contains(KadaiDate.jst.component(.month, from: Date())) {
            Section {
                Text("来年度のQの日程が未入力です。大学の授業日程を見て「授業日程」から入力してください。")
                    .font(.subheadline)
                    .foregroundStyle(Theme.dangerRed)
            }
            .kadaiRow()
        }
        Section {
            AdminRow("最終取得", s.lastSyncAt.map { JSTFormat.full($0) + (s.lastSyncAgeSec.map { "（\($0)秒前）" } ?? "") } ?? "まだありません")
            AdminRow("取得間隔", "\(s.intervalSec)秒")
            AdminRow("連続失敗", "\(s.failCount)回", isError: s.failCount > 0)
            AdminRow("登録者", "\(s.userCount)人")
            AdminRow("通知の送り先", "\(s.pushCount)件")
            AdminRow("コース", "\(s.courseCount)件")
            AdminRow("課題", "\(s.assignmentCount)件")
            if let at = s.adminTokenExpiresAt {
                AdminRow("運用者のトークンの期限", "\(JSTFormat.full(at))（\(JSTFormat.daysLeftText(at, now: Date()))）")
            }
            AdminRow("トークンの自動延長", s.extendSummary.text, isError: s.extendSummary.isError)
            AdminRow("Canvas連携", "\(s.canvasLinkedCount)人" + (s.canvasInvalidCount > 0 ? "（切れている：\(s.canvasInvalidCount)人）" : ""))
            if let c = quarters?.current {
                AdminRow("今のQ", "\(c.year)年度 \(c.quarter)Q\(c.estimated ? "（推定）" : "")")
            }
        } header: {
            SectionTitle("取得の様子")
        }
        .kadaiRow()
        if let e = s.lastError {
            Section {
                Text(e).font(.footnote).textSelection(.enabled)
            } header: {
                SectionTitle("直近のエラー" + (s.lastErrorAt.map { "（\(JSTFormat.full($0))）" } ?? ""))
            }
            .kadaiRow()
        }
    }

    private func portalSection(_ p: AdminPortal) -> some View {
        Section {
            if !p.enabled {
                Text("無効です。サーバーの .env に PORTAL_USER_ID と PORTAL_PASSWORD を書くと、毎日 \(p.syncTimes.joined(separator: "・")) に取り込みます。")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            } else {
                if p.authInvalid {
                    Text("ログインできずに止まっています。.env の ID・パスワードを確かめてから「今すぐ取得」で再開してください。")
                        .font(.subheadline)
                        .foregroundStyle(Theme.dangerRed)
                }
                AdminRow("取得の時刻", p.syncTimes.joined(separator: "・"))
                AdminRow("最後に成功", p.lastOkAt.map(JSTFormat.full) ?? "まだありません")
                AdminRow("掲示中の休講など", "\(p.noticesActive)件")
                AdminRow("お知らせ", "\(p.messagesTotal)件（表示 \(p.messagesVisible)件）")
                if let e = p.lastError {
                    Text("\(p.lastErrorAt.map(JSTFormat.full) ?? "")：\(e)").font(.footnote).foregroundStyle(Theme.muted)
                }
                Button(p.running ? "取得中…" : "今すぐ取得") { Task { await syncPortal() } }
                    .disabled(busy || p.running)
                NavigationLink("お知らせを見る（表示・非表示を決める）") { NoticesView() }
                if let portalMessage { Text(portalMessage).font(.footnote).foregroundStyle(Theme.muted) }
            }
        } header: {
            SectionTitle("大学ポータル")
        }
        .kadaiRow()
    }

    private func timetableSection(_ t: AdminTimetable) -> some View {
        Section {
            if !t.enabled {
                Text("取り込みは設定されていません（.env の GOOGLE_*）。").font(.footnote).foregroundStyle(Theme.muted)
            } else {
                if t.authInvalid {
                    Text("時間割を読む Google の許可が無効です。scripts/google_auth.py でやり直し、「今すぐ取得」を押してください。")
                        .font(.subheadline)
                        .foregroundStyle(Theme.dangerRed)
                }
                AdminRow("最終取得", t.lastOkAt.map(JSTFormat.full) ?? "まだありません")
                AdminRow("行数", "\(t.activeRowCount)行" + (t.year.map { "（\($0)年度）" } ?? ""))
                if let s = t.lastSummary {
                    AdminRow("直近の反映", "変更\(s["changed"]?.intValue ?? 0)・追加\(s["added"]?.intValue ?? 0)・削除\(s["removed"]?.intValue ?? 0)")
                }
                AdminRow("通知待ちの変更", "\(t.pendingChangeCount)件")
                AdminRow("連続失敗", "\(t.failCount)回", isError: t.failCount > 0)
                if let e = t.lastError { Text(e).font(.footnote).foregroundStyle(Theme.muted) }
                Button("今すぐ取得") { Task { await syncTimetable() } }
                    .disabled(busy)
                if let timetableMessage { Text(timetableMessage).font(.footnote).foregroundStyle(Theme.muted) }
            }
        } header: {
            SectionTitle("学部時間割（教室）")
        }
        .kadaiRow()
    }

    private func load() async {
        guard let api = model.services.api() else { return }
        do {
            status = try await api.adminStatus()
            health = try await api.adminHealth()
            portal = try await api.adminPortal()
            timetable = try await api.adminTimetable()
            quarters = try await api.adminQuarters()
            error = nil
        } catch {
            self.error = model.message(for: error)
        }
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

    private func syncPortal() async {
        await run { api in
            try await api.adminPortalSync()
            portalMessage = "取得を始めました。1〜3分ほどかかります。下に引っ張ると状況を読み直します。"
            portal = try await api.adminPortal()
        }
    }

    private func syncTimetable() async {
        timetableMessage = "取得中…"
        await run { api in
            timetableMessage = try await api.adminTimetableSync().text
            timetable = try await api.adminTimetable()
        }
        if timetableMessage == "取得中…" { timetableMessage = nil }
    }

    private func testPush() async {
        await run { api in
            let sent = try await api.adminPatchTestPush()
            pushMessage = sent > 0 ? "自分の端末\(sent)件に送りました。" : "送り先がありません（この端末の通知の設定を確かめてください）。"
        }
    }
}
