#if canImport(ActivityKit) && os(iOS)
import ActivityKit
import Foundation

/// Main App と KadaiWidgets の両ターゲットから同一モジュール名 (`KadaiCore.DeadlineActivityAttributes`) で参照する Live Activity 属性。
public struct DeadlineActivityAttributes: ActivityAttributes, Sendable {
    public struct ContentState: Codable, Hashable, Sendable {
        public var statusText: String

        public init(statusText: String) {
            self.statusText = statusText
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
