import SwiftUI
import KadaiCore

/// 初回登録（招待コード）とワンタイムコードでのログイン。
struct LoginView: View {
    @EnvironmentObject private var model: AppModel

    enum Mode: String, CaseIterable, Identifiable {
        case register = "招待コードで登録"
        case code = "ワンタイムコード"
        var id: String { rawValue }
    }

    @State private var mode: Mode = .register
    @State private var inviteCode = ""
    @State private var displayName = ""
    @State private var oneTimeCode = ""
    @State private var busy = false
    @State private var message: String?

    var body: some View {
        NavigationStack {
            Form {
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

                switch mode {
                case .register:
                    Section {
                        TextField("招待コード", text: $inviteCode)
                            .textInputAutocapitalization(.characters)
                            .autocorrectionDisabled()
                        TextField("表示名", text: $displayName)
                    } footer: {
                        Text("招待コードは運用者から受け取ってください。表示名はあとから変えられます。")
                    }
                    .listRowBackground(Theme.card)
                case .code:
                    Section {
                        TextField("ワンタイムコード", text: $oneTimeCode)
                            .textInputAutocapitalization(.characters)
                            .autocorrectionDisabled()
                    } footer: {
                        Text("すでに使っている端末（PWA など）の設定で発行したコードを入れます。")
                    }
                    .listRowBackground(Theme.card)
                }

                if let message {
                    Section { Text(message).foregroundStyle(Theme.dangerRed) }
                }
            }
            .scrollContentBackground(.hidden)
            .background(Theme.bg)
            // 一覧の行に入れると角が切れるので、下の端に置く
            .safeAreaBar(edge: .bottom) { submitButton }
            .navigationTitle("課題リマインダー")
        }
    }

    private var submitButton: some View {
        Button {
            Task { await submit() }
        } label: {
            Group {
                if busy { ProgressView() } else { Text(mode == .register ? "登録してはじめる" : "ログイン") }
            }
            .frame(maxWidth: .infinity)
        }
        .buttonStyle(.kadaiPrimary)
        .controlSize(.large)
        .disabled(!canSubmit || busy)
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
    }

    private var canSubmit: Bool {
        switch mode {
        case .register: return !inviteCode.trimmingCharacters(in: .whitespaces).isEmpty && !displayName.trimmingCharacters(in: .whitespaces).isEmpty
        case .code: return !oneTimeCode.trimmingCharacters(in: .whitespaces).isEmpty
        }
    }

    private func submit() async {
        let url = AppServices.defaultServerURL
        busy = true
        message = nil
        defer { busy = false }
        let api = URLSessionKadaiAPI(baseURL: url, tokenProvider: { nil })
        do {
            let auth: IosAuth
            switch mode {
            case .register:
                auth = try await api.register(
                    inviteCode: inviteCode.trimmingCharacters(in: .whitespaces),
                    displayName: displayName.trimmingCharacters(in: .whitespaces)
                )
            case .code:
                auth = try await api.deviceLogin(code: oneTimeCode.trimmingCharacters(in: .whitespaces))
            }
            model.didLogin(token: auth.sessionToken, serverURL: url, me: auth.me)
        } catch let e as KadaiAPIError {
            switch e {
            case .network: message = "サーバーに接続できません。電波の状態を確認してください"
            case .http(let code) where code == 429: message = "試行が多すぎます。しばらくしてからやり直してください"
            case .http, .unauthorized: message = "コードが正しくないか、期限が切れています"
            case .decoding: message = "サーバーの応答を読めませんでした。アプリが古いかもしれません"
            }
        } catch {
            message = "ログインに失敗しました"
        }
    }
}
