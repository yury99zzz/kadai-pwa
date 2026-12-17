import Foundation
import UserNotifications
import WidgetKit
import KadaiCore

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
        let doneAction = UNNotificationAction(
            identifier: ActionID.markDone,
            title: "提出済みにする",
            options: []
        )
        let snoozeAction = UNNotificationAction(
            identifier: ActionID.snooze30m,
            title: "30分後に再通知",
            options: []
        )
        let muteAction = UNNotificationAction(
            identifier: ActionID.mute,
            title: "ミュート",
            options: [.destructive]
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

    public func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let action = response.actionIdentifier
        let formatter = ISO8601DateFormatter()
        let stamp = formatter.string(from: Date())
        let summary: String

        switch action {
        case ActionID.markDone:
            summary = "「提出済みにする」を実行 (\(stamp))"
            if var snap = SharedStorage.shared.getCompressedCodable(
                WidgetPreviewSnapshot.self,
                forKey: SharedStorage.Keys.widgetSnapshot
            ), !snap.items.isEmpty {
                snap.items[0].isDone = true
                snap.updatedAt = Date()
                snap.note = "通知アクションから提出済みに更新"
                try? SharedStorage.shared.setCompressedCodable(snap, forKey: SharedStorage.Keys.widgetSnapshot)
                WidgetCenter.shared.reloadAllTimelines()
            }
        case ActionID.snooze30m:
            summary = "「30分後に再通知」を実行 (\(stamp))"
        case ActionID.mute:
            summary = "「ミュート」を実行 (\(stamp))"
        case UNNotificationDefaultActionIdentifier:
            summary = "通知本体をタップして起動 (\(stamp))"
        default:
            summary = "アクション: \(action) (\(stamp))"
        }

        try? SharedStorage.shared.setString(summary, forKey: SharedStorage.Keys.lastNotificationAction)
        onActionReceived?(summary)
        completionHandler()
    }
}
