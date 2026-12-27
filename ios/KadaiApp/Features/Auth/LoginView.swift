import SwiftUI
import KadaiCore

/// 初回登録（招待コード）とワンタイムコードでのログイン。
struct LoginView: View {
    @EnvironmentObject private var model: AppModel

    enum Mode: String, CaseIterable, Identifiable {
        case register = "はじめて使う"
        case code = "コードでログイン"
        var id: String { rawValue }
    }

    private enum Field { case invite, name, code }

    /// この端末で使っていた人には、登録し直さないようにコードでのログインを先に出す
    @State private var mode: Mode = LoginHint.current == nil ? .register : .code
    @State private var inviteCode = ""
    @State private var displayName = ""
    @State private var oneTimeCode = ""
    @State private var busy = false
    @State private var message: String?
    @FocusState private var focus: Field?

    var body: some View {
        NavigationStack {
            Form {
                introSection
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
            .navigationTitle("課題リマインダー")
            .onChange(of: mode) { _, _ in message = nil }
        }
    }

    private var introSection: some View {
        Section {
            VStack(alignment: .leading, spacing: 8) {
                Text("Canvas の課題を、締切の前に知らせます。")
                Text("1. 登録　2. Canvas と連携　3. 通知を許可")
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
                Text("登録し直さず、「コードでログイン」を使ってください。登録し直すと別のアカウントになり、提出済みの記録と Canvas 連携は引き継がれません。")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
        }
        .listRowBackground(Theme.card)
    }

    @ViewBuilder
    private var registerSections: some View {
        Section {
            TextField("招待コード", text: $inviteCode)
                .textInputAutocapitalization(.characters)
                .autocorrectionDisabled()
                .focused($focus, equals: .invite)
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
            Text("招待コードは運用者から受け取ってください。表示名はあとから変えられます。")
            Text("カレンダーの予定などで、ほかのメンバーに表示名が見えます。大学の ID やパスワードは使いません。")
        }
    }

    /// 文は Web 版の登録画面と同じ中身
    private var storedSection: some View {
        Section {
            DisclosureGroup("保存するもの・ほかの人に見えるもの") {
                VStack(alignment: .leading, spacing: 8) {
                    Text("登録で保存するのは、表示名、受講しているコース、提出済み・ミュートの記録、カレンダーの予定、通知の送り先です。大学の ID やパスワードは預かりません。")
                    Text("・表示名は、カレンダーの予定に人を加える時に、ほかのメンバーにも見えます。")
                    Text("・課題の提出状況は、ほかのメンバーには見えません。運用者は、管理のために確認できます。")
                    Text("・Canvas と連携して使います。連携すると、小テストの回答と得点も保存します。「みんなの回答」が使える時は、同じコースの連携した人に表示名つきで見えます。連携のあとに自分の分を出さない設定にもできます。")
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
            return !trimmed(inviteCode).isEmpty && !trimmed(displayName).isEmpty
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
                auth = try await api.register(inviteCode: trimmed(inviteCode), displayName: trimmed(displayName))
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
