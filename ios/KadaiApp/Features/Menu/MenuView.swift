import KadaiCore
import SwiftUI

enum MenuDestination: Hashable, Sendable {
    case notify
    case account
    case storage
    case canvas
    case quiz
    case notices
    case patchNotes(String?)
    case admin
}

/// メニュー。並びと言葉は、新しいデザインにする前の Web 版（MenuPage.tsx）と同じ。
/// まだアプリに入っていない画面は、Web 版を開く（行の右に外へ出る矢印を付ける）。
struct MenuView: View {
    @EnvironmentObject private var model: AppModel
    @State private var path: [MenuDestination] = []
    @AppStorage(Appearance.key) private var appearance = Appearance.dark

    var body: some View {
        NavigationStack(path: $path) {
            List {
                Section {
                    NavigationLink(value: MenuDestination.notices) {
                        MenuRow(icon: "megaphone", title: "大学からのお知らせ", desc: noticesDesc, isAlert: !model.unreadNoticeIds.isEmpty)
                    }
                    .kadaiRow()
                }

                Section {
                    NavigationLink(value: MenuDestination.notify) {
                        MenuRow(icon: "bell", title: "通知", desc: notifyDesc, isAlert: model.notificationsAllowed == false)
                    }
                    .kadaiRow()
                    NavigationLink(value: MenuDestination.canvas) {
                        MenuRow(icon: "link", title: "Canvas連携", desc: canvasDesc, isAlert: model.canvasStatus == "invalid")
                    }
                    .kadaiRow()
                    if model.me?.quizShareAvailable == true {
                        NavigationLink(value: MenuDestination.quiz) {
                            MenuRow(icon: "list.clipboard", title: "小テスト", desc: "みんなの回答")
                        }
                        .kadaiRow()
                    }
                    NavigationLink(value: MenuDestination.account) {
                        MenuRow(icon: "person", title: "アカウント", desc: accountDesc)
                    }
                    .kadaiRow()
                    NavigationLink(value: MenuDestination.storage) {
                        MenuRow(icon: "arrow.down.circle", title: "端末に保存したファイル", desc: "電波がなくても開ける資料の整理")
                    }
                    .kadaiRow()
                    appearanceRow
                } header: {
                    SectionTitle("設定")
                }

                Section {
                    NavigationLink(value: MenuDestination.patchNotes(nil)) {
                        MenuRow(icon: "clock.arrow.circlepath", title: "パッチノート", desc: "アプリの更新内容")
                    }
                    .kadaiRow()
                    if model.me?.isAdmin == true {
                        NavigationLink(value: MenuDestination.admin) {
                            MenuRow(icon: "checkmark.shield", title: "管理", desc: "運用者だけ")
                        }
                        .kadaiRow()
                    }
                } header: {
                    SectionTitle("このアプリについて")
                }

                Section {
                    webRow(
                        "seat/index.html", "せーので席決め",
                        "飲み会などの席を、みんなで「せーの」で決める。ログインなしで誰でも参加できる", icon: "chair"
                    )
                } header: {
                    SectionTitle("遊び")
                } footer: {
                    Text("矢印（↗）の付いた項目は、Web 版が開きます。\nアプリの版：\(Self.version)")
                }
            }
            .kadaiList()
            .navigationTitle("メニュー")
            .toolbarTitleDisplayMode(.inlineLarge)
            .navigationDestination(for: MenuDestination.self) { dest in
                switch dest {
                case .notify: NotifySettingsView()
                case .account: AccountSettingsView()
                case .storage: StorageSettingsView()
                case .canvas: CanvasSettingsView()
                case .quiz: QuizSettingsView()
                case .notices: NoticesView()
                case .patchNotes(let id): PatchNotesView(target: id)
                case .admin: AdminView()
                }
            }
        }
        .task { await model.refreshNotificationStatus() }
        .onAppear { consume(model.pendingTarget) }
        .onChange(of: model.pendingTarget) { _, target in consume(target) }
    }

    private func consume(_ target: RouteTarget?) {
        let destination: MenuDestination
        switch target {
        case .notifySettings: destination = .notify
        case .notices: destination = .notices
        case .patchNotes(let id): destination = .patchNotes(id)
        case .admin: destination = .admin
        default: return
        }
        path = [destination]
        model.pendingTarget = nil
    }

    /// その場で選ぶ（別の画面は開かない）
    private var appearanceRow: some View {
        Menu {
            Picker("画面の色", selection: $appearance) {
                ForEach(Appearance.allCases) { Text($0.label).tag($0) }
            }
        } label: {
            HStack(spacing: 8) {
                MenuRow(icon: "circle.lefthalf.filled", title: "画面の色", desc: appearance.label)
                Spacer(minLength: 0)
                Image(systemName: "chevron.up.chevron.down")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(Theme.muted)
                    .accessibilityHidden(true)
            }
            .contentShape(Rectangle())
        }
        .kadaiRow()
    }

    @ViewBuilder
    private func webRow(_ page: String, _ title: String, _ desc: String, icon: String, isAlert: Bool = false) -> some View {
        if let url = model.services.session.serverURL?.appendingPathComponent(page) {
            Link(destination: url) {
                HStack(spacing: 8) {
                    MenuRow(icon: icon, title: title, desc: desc, isAlert: isAlert)
                    Spacer(minLength: 0)
                    Image(systemName: "arrow.up.right")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(Theme.muted)
                        .accessibilityLabel("Web 版で開く")
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .kadaiRow()
        }
    }

    private var noticesDesc: String {
        let count = model.unreadNoticeIds.count
        return count > 0 ? "新しいお知らせが\(count)件あります" : "ポータルに届いたお知らせ（添付ファイルも見られます）"
    }

    private var notifyDesc: String {
        switch model.notificationsAllowed {
        case .some(true): return "オン"
        case .some(false): return "オフ：締切のお知らせが届きません"
        case .none: return "締切の前のお知らせ"
        }
    }

    private var canvasDesc: String {
        if model.canvasStatus == "invalid" { return "連携が切れています。つなぎ直してください" }
        if model.me?.isAdmin == true, !model.canvasLinked { return "運用者のトークンで取得中" }
        return model.canvasLinked ? "連携中" : "未連携（つなぐと、提出済みが自動で付きます）"
    }

    private var accountDesc: String {
        model.me.map { "\($0.displayName)・この端末の登録" } ?? "この端末の登録"
    }

    private static var version: String {
        let info = Bundle.main.infoDictionary
        let v = info?["CFBundleShortVersionString"] as? String ?? "?"
        let build = info?["CFBundleVersion"] as? String ?? "?"
        return "\(v)（\(build)）"
    }
}

/// メニューの 1 行：アイコン＋名前と説明
struct MenuRow: View {
    let icon: String
    let title: String
    let desc: String
    var isAlert = false

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .font(.body)
                .foregroundStyle(Theme.accent)
                .frame(minWidth: 24)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text(title).font(.body.weight(.semibold)).foregroundStyle(.primary)
                // 注意は色ではなく、記号と太字で出す
                HStack(alignment: .firstTextBaseline, spacing: 4) {
                    if isAlert {
                        Image(systemName: "exclamationmark.circle.fill").accessibilityHidden(true)
                    }
                    Text(desc).multilineTextAlignment(.leading)
                }
                .font(.footnote.weight(isAlert ? .semibold : .regular))
                .foregroundStyle(isAlert ? Color.primary : Theme.muted)
            }
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }
}


private struct QuizSettingsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var draft: Bool?
    @State private var failed = false

    var body: some View {
        List {
            if let me = model.me, me.quizShareAvailable == true {
                Section {
                    Toggle("自分の回答と得点を、表示名つきで見せる", isOn: Binding(
                        get: { draft ?? me.quizShareAnswers ?? false },
                        set: { value in
                            draft = value
                            failed = false
                            Task {
                                let ok = await model.updateMe(MePatch(quizShareAnswers: value))
                                failed = !ok
                                draft = nil
                            }
                        }
                    ))
                    .disabled(draft != nil)
                    if failed {
                        Text("設定を変更できませんでした。通信状態を確認してください。").foregroundStyle(Theme.dangerRed)
                    }
                } header: {
                    SectionTitle("みんなの回答")
                } footer: {
                    Text("見られるのは、Canvasと連携している、同じコースの人です。オフにすると、集計にも一覧にも出ません。")
                }
                .kadaiRow()
            }
        }
        .kadaiList()
        .navigationTitle("小テスト")
    }
}
