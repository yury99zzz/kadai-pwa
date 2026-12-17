import SwiftUI
import KadaiCore

@main
struct KadaiApp: App {
    @State private var lastDeepLink: String = SharedStorage.shared.getString(forKey: SharedStorage.Keys.lastDeepLink) ?? "未受信"
    @State private var lastNotifAction: String = SharedStorage.shared.getString(forKey: SharedStorage.Keys.lastNotificationAction) ?? "未実行"

    init() {
        NotificationHandler.shared.registerCategories()
    }

    var body: some Scene {
        WindowGroup {
            PrototypeCheckView(
                lastDeepLink: $lastDeepLink,
                lastNotifAction: $lastNotifAction
            )
            .onAppear {
                NotificationHandler.shared.onActionReceived = { summary in
                    Task { @MainActor in
                        lastNotifAction = summary
                    }
                }
            }
            .onOpenURL { url in
                let formatted = "\(url.absoluteString) (\(Self.timeText()))"
                lastDeepLink = formatted
                try? SharedStorage.shared.setString(formatted, forKey: SharedStorage.Keys.lastDeepLink)
            }
        }
    }

    private static func timeText() -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "ja_JP")
        f.timeZone = TimeZone(identifier: "Asia/Tokyo")
        f.dateFormat = "MM/dd HH:mm:ss"
        return f.string(from: Date())
    }
}
