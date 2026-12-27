import Foundation

/// 一覧の下に出す「元に戻す」の中身。
public struct UndoOffer: Equatable, Sendable {
    public let assignmentId: String
    public let title: String
    public let action: MutationAction

    /// 未提出の課題を提出済み・ミュートにした時だけ出す。
    /// ほかの状態からの操作は、戻すと元と違う状態（未提出）になるので出さない。
    public init?(action: MutationAction, assignmentId: String, title: String, previous: AssignmentStatus) {
        guard previous == .pending, action == .done || action == .mute else { return nil }
        self.assignmentId = assignmentId
        self.title = title
        self.action = action
    }

    public var key: String { "\(action.rawValue)-\(assignmentId)" }

    public var message: String {
        action == .done
            ? "「\(title)」を提出済みにしました。"
            : "「\(title)」をミュートしました。通知は届きません。"
    }

    public var undoAction: MutationAction { action == .done ? .undone : .unmute }
}
