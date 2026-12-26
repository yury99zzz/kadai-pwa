import SwiftUI
import KadaiCore

@main
struct KadaiApp: App {
    @StateObject private var model = AppModel.shared
    @Environment(\.scenePhase) private var scenePhase

    init() {
        NotificationHandler.shared.registerCategories()
        MarkAssignmentDoneIntent.inApp = { id in await AppModel.shared.perform(.done, assignmentId: id) }
        #if DEBUG
        if let link = DemoMode.startLink { AppModel.shared.route(link) }
        #endif
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(model)
                .onOpenURL { url in
                    // Bark の通知タップ・ショートカットなどから来る kadai:// を行き先に変える
                    if let link = DeepLink.parse(url) { model.route(link) }
                }
                .onChange(of: scenePhase) { _, phase in
                    if phase == .active, model.loggedIn {
                        Task {
                            await model.refreshNotificationStatus()
                            await model.sync()
                        }
                    }
                }
        }
    }
}
