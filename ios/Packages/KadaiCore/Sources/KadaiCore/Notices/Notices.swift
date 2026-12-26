import Foundation

// 大学からのお知らせ（backend/app/api/portal.py）とパッチノート。

public struct PortalMessage: Codable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var title: String
    public var sender: String
    public var receivedAt: Date?
    public var hasAttachments: Bool
    // ここから下は運用者にだけ返る
    public var visible: Bool?
    public var visibility: String?
    public var recipientsStudents: Int?
    public var detailOk: Bool?
}

public struct PortalAttachment: Codable, Sendable, Equatable {
    public var index: Int
    public var name: String
    public var filename: String?
    public var size: Int?
    public var available: Bool

    /// 端末に保存する時の名前。パスの区切りや先頭の点を含まないようにする
    public var safeFileName: String {
        let raw = filename ?? name
        let last = raw.split(whereSeparator: { $0 == "/" || $0 == "\\" }).last.map(String.init) ?? ""
        let cleaned = String(last.drop(while: { $0 == "." })).trimmingCharacters(in: .whitespaces)
        return cleaned.isEmpty ? "file" : String(cleaned.suffix(100))
    }
}

public struct PortalMessageDetail: Codable, Sendable, Equatable {
    public var id: Int
    public var body: String
    public var urls: [String]
    public var attachments: [PortalAttachment]
    public var postedTo: Date?
    public var detailOk: Bool?
}

public struct PatchNote: Codable, Sendable, Equatable, Identifiable {
    public var id: String
    public var date: String
    public var title: String
    public var summary: String
    public var items: [String]

    /// 「2026-12-03」→「2026年12月3日」。形式が違えばそのまま
    public var dateText: String {
        let p = date.split(separator: "-").compactMap { Int($0) }
        return p.count == 3 ? "\(p[0])年\(p[1])月\(p[2])日" : date
    }
}

extension URLSessionKadaiAPI {
    public func fetchPortalMessages() async throws -> [PortalMessage] {
        try await get([PortalMessage].self, "api/portal/messages")
    }

    public func fetchPortalMessage(id: Int) async throws -> PortalMessageDetail {
        try await get(PortalMessageDetail.self, "api/portal/messages/\(id)")
    }

    public func fetchPortalFile(messageId: Int, index: Int) async throws -> Data {
        try await call("api/portal/messages/\(messageId)/files/\(index)", timeout: 120)
    }

    /// 運用者だけ：メンバーへの表示（auto / show / hide）
    public func setPortalVisibility(messageId: Int, visibility: String) async throws {
        let body = try JSONSerialization.data(withJSONObject: ["visibility": visibility])
        _ = try await call("api/admin/portal/messages/\(messageId)/visibility", method: "PUT", json: body)
    }

    public func fetchPatchNotes() async throws -> [PatchNote] {
        try await get([PatchNote].self, "api/patch-notes")
    }
}
