import Foundation
import UserNotifications
import KadaiCore

/// ローカル通知のカテゴリと、通知の長押しアクション（提出済み・30 分後に再通知・ミュート）。
/// アクションはアプリを開かずに実行される。画面の操作と同じ道（AppModel.perform）を通し、
/// 端末内 DB の更新・送信・通知の再計画・ウィジェットとロック画面の更新までしてから完了を返す。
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
        // ミュートはお知らせが出なくなるので、ロックを解いてから
        let muteAction = UNNotificationAction(
            identifier: ActionID.mute, title: "ミュート", options: [.destructive, .authenticationRequired]
        )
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

    /// iPhone の設定の「通知」から、このアプリの通知の画面を開く
    public func userNotificationCenter(_ center: UNUserNotificationCenter, openSettingsFor notification: UNNotification?) {
        Task { @MainActor in AppModel.shared.route(.settings(paired: false)) }
    }

    public func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let action = response.actionIdentifier
        let assignmentId = response.notification.request.content.userInfo["assignment_id"] as? String
        let stamp = ISO8601DateFormatter().string(from: Date())
        // サーバーからの通知と端末のまとめの通知は、行き先を kadai:// で持つ
        let pushURL = response.notification.request.content.userInfo["url"] as? String
        let finish = completionHandler

        // 完了の返事はメインスレッドで返す
        Task { @MainActor in
            var summary = "アクション: \(action) (\(stamp))"
            switch action {
            case ActionID.markDone:
                summary = "「提出済みにする」を実行 (\(stamp))"
                if let id = assignmentId { await AppModel.shared.perform(.done, assignmentId: id) }
            case ActionID.mute:
                summary = "「ミュート」を実行 (\(stamp))"
                if let id = assignmentId { await AppModel.shared.perform(.mute, assignmentId: id) }
            case ActionID.snooze30m:
                summary = "「30分後に再通知」を実行 (\(stamp))"
                if let id = assignmentId,
                   let a = (try? AppServices.shared.db.assignments())?.first(where: { $0.id == id }) {
                    let n = LocalNotificationAllocator.snooze(a, now: Date())
                    try? await UNUserNotificationCenter.current().add(NotificationScheduler.request(for: n, now: Date()))
                }
            case UNNotificationDefaultActionIdentifier:
                summary = "通知本体をタップして起動 (\(stamp))"
                if let link = pushURL.flatMap({ URL(string: $0) }).flatMap({ DeepLink.parse($0) }) {
                    AppModel.shared.route(link)
                } else if let id = assignmentId {
                    AppModel.shared.route(.assignment(id: id))
                }
            default:
                break
            }
            try? SharedStorage.shared.setString(summary, forKey: SharedStorage.Keys.lastNotificationAction)
            self.onActionReceived?(summary)
            AppModel.shared.reload()
            finish()
        }
    }
}
