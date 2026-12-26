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
    @State private var serverText = AppServices.shared.session.serverURL?.absoluteString ?? ""
    @State private var inviteCode = ""
    @State private var displayName = ""
    @State private var oneTimeCode = ""
    @State private var busy = false
    @State private var message: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("サーバー") {
                    TextField("例: kadai.duckdns.org", text: $serverText)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                }
                Picker("方法", selection: $mode) {
                    ForEach(Mode.allCases) { Text($0.rawValue).tag($0) }
                }
                .pickerStyle(.segmented)
                .listRowBackground(Color.clear)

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
                case .code:
                    Section {
                        TextField("ワンタイムコード", text: $oneTimeCode)
                            .textInputAutocapitalization(.characters)
                            .autocorrectionDisabled()
                    } footer: {
                        Text("すでに使っている端末（PWA など）の設定で発行したコードを入れます。")
                    }
                }

                if let message {
                    Section { Text(message).foregroundStyle(Theme.dangerRed) }
                }

                Section {
                    Button {
                        Task { await submit() }
                    } label: {
                        HStack {
                            Spacer()
                            if busy { ProgressView() } else { Text(mode == .register ? "登録してはじめる" : "ログイン").bold() }
                            Spacer()
                        }
                    }
                    .disabled(!canSubmit || busy)
                }
            }
            .navigationTitle("課題リマインダー")
        }
    }

    private var canSubmit: Bool {
        guard SessionStore.normalizeServerURL(serverText) != nil else { return false }
        switch mode {
        case .register: return !inviteCode.trimmingCharacters(in: .whitespaces).isEmpty && !displayName.trimmingCharacters(in: .whitespaces).isEmpty
        case .code: return !oneTimeCode.trimmingCharacters(in: .whitespaces).isEmpty
        }
    }

    private func submit() async {
        guard let url = SessionStore.normalizeServerURL(serverText) else {
            message = "サーバーのアドレスを確認してください（https で始まる必要があります）"
            return
        }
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
            // 新しく登録した人には、ホームに「はじめの設定」を出す
            UserDefaults.standard.set(mode == .register, forKey: SetupCard.key)
            model.didLogin(token: auth.sessionToken, serverURL: url, me: auth.me)
        } catch let e as KadaiAPIError {
            switch e {
            case .network: message = "サーバーに接続できません。電波とアドレスを確認してください"
            case .http(let code) where code == 429: message = "試行が多すぎます。しばらくしてからやり直してください"
            case .http, .unauthorized: message = "コードが正しくないか、期限が切れています"
            case .decoding: message = "サーバーの応答を読めませんでした。アプリが古いかもしれません"
            }
        } catch {
            message = "ログインに失敗しました"
        }
    }
}
