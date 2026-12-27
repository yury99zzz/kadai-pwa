import Foundation

/// 認証・端末設定・課題詳細まわりの API（SyncEngine が使う KadaiAPI とは別に、画面から直接呼ぶもの）。
extension URLSessionKadaiAPI {
    private func sendJSON<B: Encodable>(path: String, method: String, body: B?) async throws -> Data {
        var req = makeRequest(path: path, method: method)
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONEncoder().encode(body)
        }
        let (data, http) = try await perform(req)
        try check(http)
        return data
    }

    /// 招待コードで新規登録。Bearer トークンが返る（ログに出さない）。断られた理由はサーバーの言葉を持つ。
    public func register(inviteCode: String, displayName: String) async throws -> IosAuth {
        let body = try JSONEncoder().encode(["invite_code": inviteCode, "display_name": displayName])
        let data = try await call("api/ios/register", method: "POST", json: body)
        return try decode(IosAuth.self, from: data)
    }

    /// 別の端末で発行したワンタイムコードでログイン。
    public func deviceLogin(code: String) async throws -> IosAuth {
        let body = try JSONEncoder().encode(["code": code])
        let data = try await call("api/ios/device-login", method: "POST", json: body)
        return try decode(IosAuth.self, from: data)
    }

    /// 通知の設定を変える。入れた項目だけがサーバーで更新される。
    public func updateMe(_ patch: MePatch) async throws -> MeInfo {
        let data = try await sendJSON(path: "api/me", method: "PATCH", body: patch)
        return try decode(MeInfo.self, from: data)
    }

    public func updateDevice(_ update: DeviceUpdate) async throws -> IosDeviceInfo {
        let data = try await sendJSON(path: "api/ios/devices/me", method: "PUT", body: update)
        return try decode(IosDeviceInfo.self, from: data)
    }

    public func fetchDevice() async throws -> IosDeviceInfo {
        let (data, http) = try await perform(makeRequest(path: "api/ios/devices/me"))
        try check(http)
        return try decode(IosDeviceInfo.self, from: data)
    }

    /// 戻り値は送れた件数（0 は失敗。サーバーは 200 で返す）
    public func sendTestPush() async throws -> Int {
        struct Result: Decodable { var sent: Int? }
        let data = try await sendJSON(path: "api/ios/devices/test-push", method: "POST", body: Optional<String>.none)
        return (try? decode(Result.self, from: data))?.sent ?? 1
    }

    /// Canvas から最新を取り直す（連携済みの時だけ。サーバー側に 1 分の制限がある）。
    public func refreshCanvas() async throws -> Bool {
        let data = try await sendJSON(path: "api/me/canvas/refresh", method: "POST", body: Optional<String>.none)
        return try decode(CanvasRefreshResponse.self, from: data).refreshed
    }

    public func fetchMySubmission(assignmentId: String) async throws -> MySubmission {
        let (data, http) = try await perform(makeRequest(path: "api/assignments/\(assignmentId)/my-submission"))
        try check(http)
        return try decode(MySubmission.self, from: data)
    }

    /// ログイン済みの直リンク（1 回限り・短時間で切れる）。保存・ログ出力しない。
    public func canvasOpenURL(assignmentId: String) async throws -> URL? {
        let data = try await sendJSON(path: "api/assignments/\(assignmentId)/canvas-open", method: "POST", body: Optional<String>.none)
        return URL(string: try decode(CanvasOpenResponse.self, from: data).url)
    }

    /// 分かれる授業の、自分の教室を選ぶ（nil は未選択に戻す）
    public func chooseRoom(courseId: Int, options: [String], room: String?) async throws {
        struct Body: Encodable { let options: String; let room: String? }
        _ = try await sendJSON(
            path: "api/courses/\(courseId)/room", method: "PUT",
            body: Body(options: options.joined(separator: " または "), room: room)
        )
    }
}
