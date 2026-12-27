import BackgroundTasks
import CoreSpotlight
import SwiftUI
import KadaiCore

/// 開いていない間も、同期して端末の通知を組み直す。実行する時刻は iOS が決める（保証はない）。
enum BackgroundRefresh {
    /// project.yml の BGTaskSchedulerPermittedIdentifiers と同じ値（署名で Bundle ID が変わっても変えない）
    static let identifier = "jp.ac.nu.cit.kadai.refresh"

    static func schedule() {
        let request = BGAppRefreshTaskRequest(identifier: identifier)
        request.earliestBeginDate = Date().addingTimeInterval(3600)
        try? BGTaskScheduler.shared.submit(request)
    }

    @MainActor
    static func run() async {
        guard AppModel.shared.loggedIn else { return }
        schedule()
        await AppModel.shared.sync()
    }
}

/// APNs の端末トークンを受け取る。
final class PushRegistrationDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        let token = deviceToken.map { String(format: "%02x", $0) }.joined()
        Task { @MainActor in await AppModel.shared.apnsTokenReceived(token) }
    }
}

@main
struct KadaiApp: App {
    @UIApplicationDelegateAdaptor(PushRegistrationDelegate.self) private var pushDelegate
    @StateObject private var model = AppModel.shared
    @Environment(\.scenePhase) private var scenePhase

    init() {
        NotificationHandler.shared.registerCategories()
        MarkAssignmentDoneIntent.inApp = { id, action in await AppModel.shared.perform(action, assignmentId: id) }
        #if DEBUG
        // 画面の確認は、前回のタブや表示を引き継がずに始める
        if DemoMode.isOn {
            UserDefaults.standard.removeObject(forKey: "home.tab")
            UserDefaults.standard.removeObject(forKey: "calendar.mode")
        }
        if let link = DemoMode.startLink { AppModel.shared.route(link) }
        #endif
    }

    var body: some Scene {
        WindowGroup {
            appRoot
                .environmentObject(model)
                .onOpenURL { url in
                    // 通知タップ・ショートカットなどから来る kadai:// を行き先に変える
                    if let link = DeepLink.parse(url) { model.route(link) }
                }
                // iPhone の検索で課題を選んだ時は、その詳細へ
                .onContinueUserActivity(CSSearchableItemActionType) { activity in
                    if let id = activity.userInfo?[CSSearchableItemActivityIdentifier] as? String {
                        model.route(.assignment(id: id))
                    }
                }
                .onChange(of: scenePhase) { _, phase in
                    if phase == .active, model.loggedIn {
                        Task {
                            await model.refreshNotificationStatus()
                            await model.syncIfStale()
                        }
                    }
                    if phase == .background, model.loggedIn { BackgroundRefresh.schedule() }
                }
        }
        .backgroundTask(.appRefresh(BackgroundRefresh.identifier)) {
            await BackgroundRefresh.run()
        }
    }

    /// DEBUG ビルドで `-kadai-proto` を付けた時だけ、デザイン比較の試作を出す（本番の画面はそのまま）
    @ViewBuilder
    private var appRoot: some View {
        #if DEBUG
        if ProtoLaunch.variant != nil {
            ProtoRootView()
        } else {
            RootView()
        }
        #else
        RootView()
        #endif
    }
}
