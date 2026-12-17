import Foundation

/// 学生番号の下 5 桁を端末内の Shared Keychain にのみ保存する（サーバーには一切送らない）。
/// Main App と KadaiShareExtension で共有する。
public final class StudentNumberStore: @unchecked Sendable {
    public static let shared = StudentNumberStore()
    private let storage: SharedStorage

    public init(storage: SharedStorage = .shared) {
        self.storage = storage
    }

    public func load() -> String {
        let value = storage.getString(forKey: SharedStorage.Keys.studentNumberV2) ?? ""
        return SubmissionNaming.isStudentNumber(value) ? value : ""
    }

    public func save(_ value: String) {
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty {
            storage.removeValue(forKey: SharedStorage.Keys.studentNumberV2)
        } else if SubmissionNaming.isStudentNumber(trimmed) {
            try? storage.setString(trimmed, forKey: SharedStorage.Keys.studentNumberV2)
        }
    }
}
