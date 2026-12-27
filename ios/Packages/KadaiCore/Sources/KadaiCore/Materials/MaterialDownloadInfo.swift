import CryptoKit
import Foundation

/// バックグラウンド転送の復元用。認証情報は照合用のダイジェストだけを残す。
public struct MaterialDownloadInfo: Codable, Sendable {
    public let id: UUID
    public let ref: MaterialDocumentRef
    private let owner: Data

    public init(ref: MaterialDocumentRef, token: String) {
        id = UUID()
        self.ref = ref
        owner = Data(SHA256.hash(data: Data(token.utf8)))
    }

    public func matches(token: String?, activeID: String?) -> Bool {
        guard let token, !token.isEmpty, activeID == id.uuidString else { return false }
        return owner == Data(SHA256.hash(data: Data(token.utf8)))
    }

    public var taskDescription: String? {
        try? JSONEncoder().encode(self).base64EncodedString()
    }

    public static func decode(_ description: String?) -> Self? {
        guard let description, let data = Data(base64Encoded: description) else { return nil }
        return try? JSONDecoder().decode(Self.self, from: data)
    }
}
