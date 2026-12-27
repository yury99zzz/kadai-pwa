import AppIntents
import Foundation
import KadaiCore
import WidgetKit

/// ウィジェットの丸いボタン。LiveActivityIntent にすると iOS はアプリ側で動かすので、
/// アプリの仕組み（端末の DB・通知の組み直し・圏外の再送）をそのまま使える。
struct MarkAssignmentDoneIntent: LiveActivityIntent {
    static var title: LocalizedStringResource = "課題を提出済みにする"
    static var isDiscoverable: Bool = false

    @Parameter(title: "課題")
    var assignmentId: String

    /// アプリの起動時に入れる（提出済みと、その取り消しの両方で使う）
    nonisolated(unsafe) static var inApp: (@Sendable (String, MutationAction) async -> Void)?

    init() {}
    init(assignmentId: String) { self.assignmentId = assignmentId }

    func perform() async throws -> some IntentResult {
        // 「元に戻す」で戻せるように、外す前の中身を控える（処理の途中の描き直しにも出るよう、先に）
        if let item = WidgetStore.load()?.upcomingAssignments.first(where: { $0.id == assignmentId }) {
            WidgetStore.rememberDone(item)
        }
        do {
            guard try await WidgetAction.apply(.done, to: assignmentId) else { return .result() }
        } catch {
            // 送れなかった時は表示を変えない
            WidgetStore.forgetDone()
            throw error
        }
        WidgetStore.remove(ids: [assignmentId])
        WidgetCenter.shared.reloadAllTimelines()
        return .result()
    }
}

/// ウィジェットの「元に戻す」。
struct UndoAssignmentDoneIntent: LiveActivityIntent {
    static var title: LocalizedStringResource = "提出済みを元に戻す"
    static var isDiscoverable: Bool = false

    @Parameter(title: "課題")
    var assignmentId: String

    init() {}
    init(assignmentId: String) { self.assignmentId = assignmentId }

    func perform() async throws -> some IntentResult {
        guard try await WidgetAction.apply(.undone, to: assignmentId) else { return .result() }
        WidgetStore.restoreDone(id: assignmentId)
        WidgetCenter.shared.reloadAllTimelines()
        return .result()
    }
}

private enum WidgetAction {
    /// 操作できた時は true。ログインした先が分からなければ false
    static func apply(_ action: MutationAction, to assignmentId: String) async throws -> Bool {
        if let inApp = MarkAssignmentDoneIntent.inApp {
            await inApp(assignmentId, action)
            return true
        }
        // アプリの外で動いた時は、サーバーへ直接送る
        let session = SessionStore()
        guard let url = session.serverURL else { return false }
        let api = URLSessionKadaiAPI(baseURL: url, tokenProvider: { session.token })
        try await api.send(PendingMutation(id: 0, assignmentId: assignmentId, action: action, createdAt: Date()))
        return true
    }
}
