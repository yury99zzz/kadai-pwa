import SwiftUI
import KadaiCore

struct RootView: View {
    @EnvironmentObject private var model: AppModel
    @State private var tab = 0
    @AppStorage(Appearance.key) private var appearance = Appearance.dark
    #if DEBUG
    @State private var showsWidgets = DemoMode.isOn && UserDefaults.standard.bool(forKey: "kadai-widgets")
    #endif

    var body: some View {
        Group {
            if model.loggedIn {
                TabView(selection: $tab) {
                    AssignmentListView()
                        .tabItem { Label("課題", systemImage: "list.clipboard") }
                        .tag(0)
                    CalendarView()
                        .tabItem { Label("カレンダー", systemImage: "calendar") }
                        .tag(1)
                    MaterialsRootView()
                        .tabItem { Label("授業", systemImage: "graduationcap") }
                        .tag(2)
                    MenuView()
                        .tabItem { Label("メニュー", systemImage: "line.3.horizontal") }
                        .tag(3)
                }
                .tint(Theme.accent)
                #if DEBUG
                .fullScreenCover(isPresented: $showsWidgets) { DemoWidgetsView() }
                #endif
                .task {
                    await model.refreshNotificationStatus()
                    await model.sync()
                }
                .onChange(of: model.deepLink) { _, link in
                    guard let link else { return }
                    handle(link)
                    model.deepLink = nil
                }
                .onAppear {
                    if let link = model.deepLink {
                        handle(link)
                        model.deepLink = nil
                    }
                }
            } else {
                LoginView()
            }
        }
        .toggleStyle(KadaiToggleStyle())
        .onAppear { Appearance.apply(appearance) }
        .onChange(of: appearance) { _, new in Appearance.apply(new) }
    }

    private func handle(_ link: DeepLink) {
        switch link {
        case .home:
            tab = 0
        case .assignment(let id), .quiz(let id, _):
            tab = 0
            model.openAssignmentId = id
        case .calendar(let date):
            tab = 1
            model.openCalendar = date.map(CalendarTarget.day) ?? .today
        case .timetable:
            tab = 1
            model.openCalendar = .timetable
        case .materials:
            tab = 2
        case .courses:
            tab = 2
            model.openMaterialsDestination = .courses
        case .syllabus:
            tab = 2
            model.openMaterialsDestination = .syllabus
        case .settings(let paired):
            tab = 3
            model.openMenuDestination = .notify
            if paired { model.barkPairedTick += 1 }
        case .notices:
            tab = 3
            model.openMenuDestination = .notices
        case .patchNotes(let id):
            tab = 3
            model.openMenuDestination = .patchNotes(id)
        case .admin:
            tab = 3
            // 起動直後は自分の情報がまだ無いので、運用者でないと分かっている時だけ止める（サーバー側でも確かめる）
            if model.me?.isAdmin != false { model.openMenuDestination = .admin }
        case .menu:
            tab = 3
        }
    }
}
