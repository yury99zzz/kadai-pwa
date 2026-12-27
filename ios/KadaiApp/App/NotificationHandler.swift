import Foundation
import UserNotifications
import KadaiCore

/// ローカル通知のカテゴリと、通知の長押しアクション（提出済み・30 分後に再通知・ミュート）。
/// アクションはアプリを開かずに実行される。端末内 DB を更新してからサーバーへ送り（圏外なら溜める）、
/// 通知の再計画までしてから完了を返す。
public final class NotificationHandler: NSObject, UNUserNotificationCenterDelegate, @unchecked Sendable {
    public static let shared = NotificationHandler()
    public static let reminderCategoryID = "ASSIGNMENT_REMINDER"

    public enum ActionID {
        public static let markDone = "MARK_DONE"
        public static let snooze30m = "SNOOZE_30M"
        public static let mute = "MUTE_ASSIGNMENT"
    }

    public var onActionReceived: (@Sendable (String) -> Void)?

    public func registerCategories() {
        let doneAction = UNNotificationAction(identifier: ActionID.markDone, title: "提出済みにする", options: [])
        let snoozeAction = UNNotificationAction(identifier: ActionID.snooze30m, title: "30分後に再通知", options: [])
        let muteAction = UNNotificationAction(identifier: ActionID.mute, title: "ミュート", options: [.destructive])
        let category = UNNotificationCategory(
            identifier: Self.reminderCategoryID,
            actions: [doneAction, snoozeAction, muteAction],
            intentIdentifiers: [],
            options: []
        )
        let center = UNUserNotificationCenter.current()
        center.setNotificationCategories([category])
        center.delegate = self
    }

    public func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .sound, .list])
    }

    public func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let action = response.actionIdentifier
        let assignmentId = response.notification.request.content.userInfo["assignment_id"] as? String
        let stamp = ISO8601DateFormatter().string(from: Date())
        // サーバーからの通知は、行き先を kadai:// で持つ
        let pushURL = response.notification.request.content.userInfo["url"] as? String
        let finish = completionHandler

        Task {
            let services = AppServices.shared
            var summary = "アクション: \(action) (\(stamp))"
            switch action {
            case ActionID.markDone:
                summary = "「提出済みにする」を実行 (\(stamp))"
                if let id = assignmentId { await Self.perform(.done, id: id, services: services) }
            case ActionID.mute:
                summary = "「ミュート」を実行 (\(stamp))"
                if let id = assignmentId { await Self.perform(.mute, id: id, services: services) }
            case ActionID.snooze30m:
                summary = "「30分後に再通知」を実行 (\(stamp))"
                if let id = assignmentId,
                   let a = (try? services.db.assignments())?.first(where: { $0.id == id }) {
                    let n = LocalNotificationAllocator.snooze(a, now: Date())
                    try? await UNUserNotificationCenter.current().add(NotificationScheduler.request(for: n, now: Date()))
                }
            case UNNotificationDefaultActionIdentifier:
                summary = "通知本体をタップして起動 (\(stamp))"
                if let link = pushURL.flatMap({ URL(string: $0) }).flatMap({ DeepLink.parse($0) }) {
                    await MainActor.run { AppModel.shared.route(link) }
                } else if let id = assignmentId {
                    await MainActor.run { AppModel.shared.route(.assignment(id: id)) }
                }
            default:
                break
            }
            try? SharedStorage.shared.setString(summary, forKey: SharedStorage.Keys.lastNotificationAction)
            self.onActionReceived?(summary)
            await MainActor.run { AppModel.shared.reload() }
            finish()
        }
    }

    /// 端末内 DB の更新 → 送信（圏外なら溜める）→ 通知の再計画 まで。SyncEngine.perform が行う。
    private static func perform(_ action: MutationAction, id: String, services: AppServices) async {
        guard let engine = services.engine else { return }
        _ = try? await engine.perform(action, assignmentId: id)
        // 「提出済みにする」の後は、Canvas で未提出かどうかを取り込んで確認の通知を予約する
        if action == .done { _ = try? await engine.sync() }
    }
}
