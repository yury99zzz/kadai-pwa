import Foundation

/// 自分の Canvas 連携の状態。トークンは含まれない。
public struct CanvasLinkInfo: Codable, Sendable, Equatable {
    /// 連携の機能がこのサーバーで使えるか
    public var available: Bool
    public var linked: Bool
    /// ok / invalid（切れた）
    public var status: String?
    /// 連携直後の初回の取得が終わったか
    public var initialSynced: Bool
    public var lastSyncAt: Date?
    public var expiresAt: Date?
    public var autoExtend: Bool
    public var lastExtendedAt: Date?
    /// nil=正常 / denied=このトークンでは延ばせない / error=一時的な失敗
    public var extendState: String?
    /// 運用者はサーバーのトークンで提出などができる（連携しなくてよい）
    public var adminToken: Bool?
    public var tokenPageUrl: String?

    /// 連携できていて、初回の取得がまだ終わっていない
    public var isAwaitingFirstSync: Bool { linked && status == "ok" && !initialSynced }

    /// 「連携の期限」の文と、赤くするか。期限が分からなければ nil（Web 版の tokenExtend.ts と同じ）
    public func expiryNote(now: Date) -> (text: String, isError: Bool)? {
        guard let expiresAt else { return nil }
        let head = "連携の期限：\(JSTFormat.full(expiresAt))（\(JSTFormat.daysLeftText(expiresAt, now: now))）。"
        let soon = expiresAt.timeIntervalSince(now) < 7 * 86_400
        if !autoExtend {
            return (head + "自動延長はオフです。期限が近づくと通知でお知らせします。切れる前にトークンを発行し直して貼り付けてください。", soon)
        }
        if extendState == "denied" {
            return (head + "このトークンでは期限を自動で延ばせませんでした。切れる前に、トークンを発行し直して貼り付けてください。", true)
        }
        if extendState == "error" { return (head + "一時的に延ばせませんでした。自動でやり直します。", false) }
        if soon { return (head + "まもなく自動で延ばします。貼り直しは要りません。", false) }
        return (head + "期限が近づくと自動で延びるので、貼り直しは要りません。", false)
    }
}

/// ログインしている端末
public struct DeviceSession: Codable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var device: String
    public var createdAt: Date
    public var lastSeenAt: Date?
    public var isCurrent: Bool
}

public struct DeviceCodeInfo: Codable, Sendable, Equatable {
    public var code: String
    public var expiresAt: Date
}

extension JSTFormat {
    /// 「12/27(日) 18:20」
    public static func full(_ date: Date) -> String {
        let p = dueParts(date)
        return "\(p.date)(\(p.weekday)) \(p.time)"
    }
}

extension URLSessionKadaiAPI {
    public func fetchCanvasLinkInfo() async throws -> CanvasLinkInfo {
        try await get(CanvasLinkInfo.self, "api/me/canvas")
    }

    /// トークンを確かめて連携する。トークンは送るだけで、端末にもログにも残さない
    public func linkCanvas(token: String) async throws -> CanvasLinkInfo {
        let body = try JSONSerialization.data(withJSONObject: ["token": token])
        return try decode(CanvasLinkInfo.self, from: try await call("api/me/canvas", method: "PUT", json: body, timeout: 60))
    }

    public func setCanvasAutoExtend(_ on: Bool) async throws -> CanvasLinkInfo {
        let body = try JSONSerialization.data(withJSONObject: ["auto_extend": on])
        return try decode(CanvasLinkInfo.self, from: try await call("api/me/canvas", method: "PATCH", json: body))
    }

    public func unlinkCanvas() async throws {
        _ = try await call("api/me/canvas", method: "DELETE")
    }

    public func fetchSessions() async throws -> [DeviceSession] {
        try await get([DeviceSession].self, "api/me/sessions")
    }

    public func deleteSession(id: Int) async throws {
        _ = try await call("api/me/sessions/\(id)", method: "DELETE")
    }

    public func createDeviceCode() async throws -> DeviceCodeInfo {
        try decode(DeviceCodeInfo.self, from: try await call("api/device-codes", method: "POST"))
    }

    /// 登録と関連するデータをすべて消す
    public func deleteAccount() async throws {
        _ = try await call("api/me", method: "DELETE", timeout: 60)
    }
}
