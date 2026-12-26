import Foundation
#if canImport(ActivityKit) && os(iOS)
import ActivityKit
#endif

/// Step I-0〜本番 Widget で Main App と WidgetKit Extension が共有する軽量スナップショット。
public struct WidgetPreviewSnapshot: Codable, Equatable, Sendable {
    public struct AssignmentItem: Codable, Equatable, Identifiable, Sendable {
        public var id: String
        public var title: String
        public var courseName: String
        public var dueAt: Date
        public var isDone: Bool

        public init(id: String, title: String, courseName: String, dueAt: Date, isDone: Bool = false) {
            self.id = id
            self.title = title
            self.courseName = courseName
            self.dueAt = dueAt
            self.isDone = isDone
        }
    }

    public var updatedAt: Date
    public var nextClassText: String
    public var items: [AssignmentItem]
    public var note: String

    public init(updatedAt: Date, nextClassText: String, items: [AssignmentItem], note: String) {
        self.updatedAt = updatedAt
        self.nextClassText = nextClassText
        self.items = items
        self.note = note
    }

    public static func sample(now: Date = Date()) -> WidgetPreviewSnapshot {
        WidgetPreviewSnapshot(
            updatedAt: now,
            nextClassText: "3限 構造力学Ⅱ @ 39202 (教室変更)",
            items: [
                AssignmentItem(
                    id: "assignment:162549",
                    title: "第０８回授業内演習",
                    courseName: "構造力学及び演習Ⅱ",
                    dueAt: now.addingTimeInterval(2 * 3600 + 15 * 60)
                ),
                AssignmentItem(
                    id: "quiz:109821",
                    title: "第７回確認小テスト",
                    courseName: "土質力学Ⅰ",
                    dueAt: now.addingTimeInterval(18 * 3600)
                )
            ],
            note: "Shared Keychain 同期テスト成功"
        )
    }
}

#if canImport(ActivityKit) && os(iOS)
/// Main App と KadaiWidgets の両ターゲットから同一モジュール名 (`KadaiCore.DeadlineActivityAttributes`) で参照する Live Activity 属性。
public struct DeadlineActivityAttributes: ActivityAttributes, Sendable {
    public struct ContentState: Codable, Hashable, Sendable {
        public var statusText: String
        public var isCompleted: Bool

        public init(statusText: String, isCompleted: Bool = false) {
            self.statusText = statusText
            self.isCompleted = isCompleted
        }
    }

    public var assignmentId: String
    public var title: String
    public var courseName: String
    public var dueAt: Date

    public init(assignmentId: String, title: String, courseName: String, dueAt: Date) {
        self.assignmentId = assignmentId
        self.title = title
        self.courseName = courseName
        self.dueAt = dueAt
    }
}
#endif
