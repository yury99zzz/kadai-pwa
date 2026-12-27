import Foundation

/// 端末の検索（Spotlight）に載せる1件。
public struct SpotlightEntry: Equatable, Sendable {
    public var id: String
    public var title: String
    public var detail: String
    public var keywords: [String]
}

public enum SpotlightPlan {
    /// 載せるのは未提出の課題だけ（提出済み・ミュートは検索に出さない）
    public static func entries(_ assignments: [LocalAssignment]) -> [SpotlightEntry] {
        assignments.filter { $0.status == .pending }.map { a in
            let due = a.dueAt.map { "\(JSTFormat.full($0)) 締切" } ?? "締切なし"
            return SpotlightEntry(
                id: a.id,
                title: a.title,
                detail: "\(a.courseName)・\(due)",
                keywords: [a.title, a.courseName, "課題"]
            )
        }
    }
}
