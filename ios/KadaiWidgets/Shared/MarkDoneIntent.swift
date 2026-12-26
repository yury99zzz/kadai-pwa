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

    /// アプリの起動時に入れる
    nonisolated(unsafe) static var inApp: (@Sendable (String) async -> Void)?

    init() {}
    init(assignmentId: String) { self.assignmentId = assignmentId }

    func perform() async throws -> some IntentResult {
        if let inApp = Self.inApp {
            await inApp(assignmentId)
        } else {
            // アプリの外で動いた時は、サーバーへ直接送る（失敗したら表示は変えない）
            let session = SessionStore()
            guard let url = session.serverURL else { return .result() }
            let api = URLSessionKadaiAPI(baseURL: url, tokenProvider: { session.token })
            try await api.send(PendingMutation(id: 0, assignmentId: assignmentId, action: .done, createdAt: Date()))
        }
        WidgetStore.remove(ids: [assignmentId])
        WidgetCenter.shared.reloadAllTimelines()
        return .result()
    }
}
