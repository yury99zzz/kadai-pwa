import SwiftUI
import KadaiCore

/// 初回登録（Canvas API トークン）とワンタイムコードでのログイン。
struct LoginView: View {
    @EnvironmentObject private var model: AppModel

    enum Mode: String, CaseIterable, Identifiable {
        case register = "はじめて使う"
        case code = "コードでログイン"
        var id: String { rawValue }
    }

    private enum Field { case token, name, code }

    /// この端末で使っていた人には、登録し直さないようにコードでのログインを先に出す
    @State private var mode: Mode = LoginHint.current == nil ? .register : .code
    @State private var token = ""
    @State private var displayName = ""
    @State private var oneTimeCode = ""
    @State private var busy = false
    @State private var message: String?
    @FocusState private var focus: Field?

    @State private var tryingDemo = false

    var body: some View {
        NavigationStack {
            Form {
                introSection
                Section {
                    Button("アカウントなしで試す（デモ）") { tryingDemo = true }
                        .disabled(busy)
                    Link("プライバシーポリシー", destination: AppServices.defaultServerURL.appendingPathComponent("privacy.html"))
                } footer: {
                    Text("架空のデータを使います。Canvas への提出や外部通信はありません。")
                }
                if let hint = LoginHint.current { hintSection(hint) }
                switch mode {
                case .register: registerSections
                case .code: codeSection
                }
                if let message {
                    Section { Text(message).foregroundStyle(Theme.dangerRed) }
                        .listRowBackground(Theme.card)
                }
            }
            .scrollContentBackground(.hidden)
            .background(Theme.bg)
            // 一覧の行に入れると角が切れるので、下の端に置く
            .safeAreaBar(edge: .bottom) { submitButton }
            .navigationTitle("Strokely")
            .fullScreenCover(isPresented: $tryingDemo, onDismiss: {
                UserDefaults.standard.removePersistentDomain(forName: "Stroke.demo")
            }) { DemoRoot() }
            .onChange(of: mode) { _, _ in message = nil }
        }
    }

    private var introSection: some View {
        Section {
            VStack(alignment: .leading, spacing: 8) {
                Text("Canvas の課題を、締切の前に知らせます。")
                Text("1. 登録と Canvas 連携　2. 通知を許可")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
            .listRowBackground(Color.clear)
            .listRowInsets(EdgeInsets(top: 0, leading: 4, bottom: 0, trailing: 4))
            Picker("ログインの方法", selection: $mode) {
                ForEach(Mode.allCases) { Text($0.rawValue).tag($0) }
            }
            .pickerStyle(.segmented)
            .listRowBackground(Color.clear)
            .listRowSeparator(.hidden)
            .listRowInsets(EdgeInsets(top: 8, leading: 0, bottom: 0, trailing: 0))
        }
        .listRowSeparator(.hidden)
    }

    private func hintSection(_ hint: LoginHint) -> some View {
        Section {
            VStack(alignment: .leading, spacing: 4) {
                Text(hint == .expired ? "ログインが外れました。" : "ログアウトしました。")
                    .font(.subheadline.weight(.semibold))
                Text("これまでの端末でワンタイムコードを発行して、「コードでログイン」を使ってください。")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
        }
        .listRowBackground(Theme.card)
    }

    @ViewBuilder
    private var registerSections: some View {
        Section {
            SecureField("Canvas API トークン", text: $token)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .focused($focus, equals: .token)
                .submitLabel(.next)
                .onSubmit { focus = .name }
            TextField("表示名", text: $displayName)
                .focused($focus, equals: .name)
                .submitLabel(.join)
                .onSubmit { startSubmit() }
        } footer: {
            registerFooter
        }
        .listRowBackground(Theme.card)

        storedSection
    }

    private var registerFooter: some View {
        VStack(alignment: .leading, spacing: 4) {
            if LoginRules.isDisplayNameTooLong(displayName) {
                Text("表示名は\(LoginRules.displayNameMax)文字までです。")
                    .foregroundStyle(Theme.dangerRed)
            }
            Text("Canvasのアカウント設定でトークンを発行してください。表示名はあとから変えられます。")
            Text("カレンダーの予定などで、ほかのメンバーに表示名が見えます。大学の ID やパスワードは使いません。")
        }
    }

    /// 文は Web 版の登録画面と同じ中身
    private var storedSection: some View {
        Section {
            DisclosureGroup("保存するもの・ほかの人に見えるもの") {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Canvas API トークンは暗号化して保存します。表示名、履修情報、提出記録、予定、通知先なども保存します。大学のパスワードは入力不要です。")
                    Text("・表示名は、カレンダーの予定に人を加える時に、ほかのメンバーにも見えます。")
                    Text("・課題の提出状況は、ほかのメンバーには見えません。運用者は、管理のために確認できます。")
                    Text("・Canvas と連携して使います。小テストの回答と得点の掲載や、正答の再利用は任意です。初期設定はオフです。")
                }
                .font(.footnote)
                .foregroundStyle(Theme.muted)
            }
            .font(.subheadline)
        }
        .listRowBackground(Theme.card)
    }

    private var codeSection: some View {
        Section {
            TextField("ワンタイムコード", text: $oneTimeCode)
                .textInputAutocapitalization(.characters)
                .autocorrectionDisabled()
                .focused($focus, equals: .code)
                .submitLabel(.go)
                .onSubmit { startSubmit() }
        } footer: {
            Text("使えている端末の「メニュー → アカウント」で発行します。手元に端末がない時は、運用者に頼んでください。")
        }
        .listRowBackground(Theme.card)
    }

    private var submitButton: some View {
        Button {
            startSubmit()
        } label: {
            submitLabelView
                .frame(maxWidth: .infinity)
        }
        .buttonStyle(.kadaiPrimary)
        .controlSize(.large)
        .disabled(!canSubmit || busy)
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
    }

    @ViewBuilder
    private var submitLabelView: some View {
        if busy {
            HStack(spacing: 8) {
                ProgressView()
                Text("確認中…")
            }
        } else {
            Text(mode == .register ? "登録してはじめる" : "ログイン")
        }
    }

    private var canSubmit: Bool {
        switch mode {
        case .register:
            return !trimmed(token).isEmpty && !trimmed(displayName).isEmpty
                && !LoginRules.isDisplayNameTooLong(displayName)
        case .code:
            return !trimmed(oneTimeCode).isEmpty
        }
    }

    private func trimmed(_ text: String) -> String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// 確定キーとボタンの両方から呼ぶ（二重に送らない）
    private func startSubmit() {
        guard canSubmit, !busy else { return }
        busy = true
        Task { await submit() }
    }

    private func submit() async {
        let url = AppServices.defaultServerURL
        let registering = mode == .register
        message = nil
        defer { busy = false }
        let api = URLSessionKadaiAPI(baseURL: url, tokenProvider: { nil })
        do {
            let auth: IosAuth
            if registering {
                auth = try await api.register(token: trimmed(token), displayName: trimmed(displayName))
            } else {
                auth = try await api.deviceLogin(code: trimmed(oneTimeCode))
            }
            model.didLogin(token: auth.sessionToken, serverURL: url, me: auth.me)
        } catch {
            let text = LoginRules.message(for: error, registering: registering)
            message = text
            AccessibilityNotification.Announcement(text).post()
        }
    }
}

private struct DemoRoot: View {
    @Environment(\.dismiss) private var dismiss
    @StateObject private var demo = AppModel(services: AppServices(demo: true))
    @State private var externalLink = false
    private let preferences = UserDefaults(suiteName: "Stroke.demo")!

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("デモ・端末内のみ").font(.caption)
                Spacer()
                Button("デモを終了") { dismiss() }
            }.padding(.horizontal).padding(.vertical, 6)
            if demo.loggedIn && demo.me == nil {
                Spacer()
                if let message = demo.banner {
                    Text(message)
                    Button("もう一度読み込む") { Task { await demo.sync() } }
                } else {
                    ProgressView("見本を準備中…")
                }
                Spacer()
            } else if demo.loggedIn {
                RootView()
                    .environmentObject(demo)
                    .defaultAppStorage(preferences)
                    .environment(\.openURL, OpenURLAction { _ in
                        externalLink = true
                        return .handled
                    })
                    .alert("デモでは外部サイトを開きません", isPresented: $externalLink) {
                        Button("閉じる") {}
                    }
            }
        }
        .task { if demo.me == nil { await demo.sync() } }
        .onChange(of: demo.loggedIn) { _, active in if !active { dismiss() } }
    }
}
