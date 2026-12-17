import Foundation

/// ログイン情報（Bearer トークンとサーバーの URL）。Main App と Extension が Keychain で共有する。
/// トークンは通信エラーでは消さない。消すのはサーバーが 401（認証切れ）を返した時だけ。
public final class SessionStore: @unchecked Sendable {
    private let storage: SharedStorage

    public init(storage: SharedStorage = .shared) {
        self.storage = storage
    }

    public var token: String? {
        let t = storage.getString(forKey: SharedStorage.Keys.sessionToken)
        return (t?.isEmpty ?? true) ? nil : t
    }

    public var serverURL: URL? {
        storage.getString(forKey: SharedStorage.Keys.serverBaseURL).flatMap { URL(string: $0) }
    }

    public var isLoggedIn: Bool { token != nil && serverURL != nil }

    public func save(token: String, serverURL: URL) throws {
        try storage.setString(token, forKey: SharedStorage.Keys.sessionToken)
        try storage.setString(serverURL.absoluteString, forKey: SharedStorage.Keys.serverBaseURL)
    }

    /// 認証切れ（401）のときだけ呼ぶ。サーバーの URL は再ログインのために残す。
    public func clearToken() {
        storage.removeValue(forKey: SharedStorage.Keys.sessionToken)
    }

    /// 入力されたサーバーの URL を整える（https 必須。ローカル開発の localhost だけ http を許す）。
    public static func normalizeServerURL(_ input: String) -> URL? {
        var s = input.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.isEmpty { return nil }
        if !s.contains("://") { s = "https://" + s }
        while s.hasSuffix("/") { s.removeLast() }
        guard let url = URL(string: s), let host = url.host, !host.isEmpty else { return nil }
        if url.scheme == "https" { return url }
        if url.scheme == "http", host == "localhost" || host == "127.0.0.1" { return url }
        return nil
    }
}
