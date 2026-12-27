import Foundation

/// 応答が返らなかった提出の控え。画面を閉じても、確認するまでは出し直させない。
public struct UnconfirmedSubmission: Codable, Sendable, Equatable {
    public var sentAt: Date
    public var sizes: [Int]

    public init(sentAt: Date, sizes: [Int]) {
        self.sentAt = sentAt
        self.sizes = sizes
    }

    private static func key(_ assignmentId: String) -> String { "unconfirmed_submit_\(assignmentId)" }

    public static func load(assignmentId: String, storage: SharedStorage = .shared) -> UnconfirmedSubmission? {
        guard let text = storage.getString(forKey: key(assignmentId)) else { return nil }
        return try? JSONDecoder().decode(UnconfirmedSubmission.self, from: Data(text.utf8))
    }

    public func save(assignmentId: String, storage: SharedStorage = .shared) {
        guard let data = try? JSONEncoder().encode(self), let text = String(data: data, encoding: .utf8) else { return }
        try? storage.setString(text, forKey: Self.key(assignmentId))
    }

    public static func clear(assignmentId: String, storage: SharedStorage = .shared) {
        storage.removeValue(forKey: key(assignmentId))
    }
}
