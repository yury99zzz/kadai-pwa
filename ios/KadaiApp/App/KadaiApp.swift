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
@MainActor
final class PushRegistrationDelegate: NSObject, UIApplicationDelegate {
    func applicationProtectedDataDidBecomeAvailable(_ application: UIApplication) {
        MaterialDownloader.protectedDataAvailable()
    }

    func application(
        _ application: UIApplication,
        handleEventsForBackgroundURLSession identifier: String,
        completionHandler: @escaping () -> Void
    ) {
        MaterialDownloader.handleEvents(identifier: identifier, completion: completionHandler)
    }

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
        // 選んでいる絞り込みを差し色にする（SwiftUI の Picker には色の指定がないので UIKit で）
        UISegmentedControl.appearance().selectedSegmentTintColor = UIColor(Theme.accent)
        UISegmentedControl.appearance().setTitleTextAttributes(
            [.foregroundColor: UIColor(Theme.onAccent)], for: .selected)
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
            RootView()
                .environmentObject(model)
                .onAppear { MaterialDownloader.restoreDownloads() }
                .environment(\.openURL, OpenURLAction { url in
                    model.noteExternalLink(url)
                    return .systemAction
                })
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
                            await model.returnedToForeground()
                        }
                    }
                    if phase == .background, model.loggedIn { BackgroundRefresh.schedule() }
                }
        }
        .backgroundTask(.appRefresh(BackgroundRefresh.identifier)) {
            await BackgroundRefresh.run()
        }
    }
}
