import SwiftUI
import KadaiCore

struct RootView: View {
    @EnvironmentObject private var model: AppModel
    @State private var tab = 0

    var body: some View {
        Group {
            if model.loggedIn {
                TabView(selection: $tab) {
                    AssignmentListView()
                        .tabItem { Label("課題", systemImage: "checklist") }
                        .tag(0)
                    CalendarWebTab()
                        .tabItem { Label("カレンダー", systemImage: "calendar") }
                        .tag(1)
                    MaterialsRootView()
                        .tabItem { Label("授業", systemImage: "books.vertical") }
                        .tag(2)
                    NavigationStack { MenuView() }
                        .tabItem { Label("メニュー", systemImage: "square.grid.2x2") }
                        .tag(3)
                }
                .tint(Theme.accent)
                .task { await model.sync() }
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
    }

    private func handle(_ link: DeepLink) {
        switch link {
        case .home:
            tab = 0
        case .assignment(let id), .quiz(let id, _):
            tab = 0
            model.openAssignmentId = id
        case .calendar, .timetable:
            tab = 1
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
            if paired { model.barkPairedTick += 1 }
        case .notices, .admin, .menu, .patchNotes:
            tab = 3
        }
    }
}

struct MenuView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        List {
            Section {
                NavigationLink {
                    SettingsView()
                } label: {
                    Label("設定", systemImage: "gearshape")
                }
            }
            if let base = model.services.session.serverURL {
                Section("Web 版で開く") {
                    Link(destination: base.appendingPathComponent("notices")) {
                        Label("大学からのお知らせ", systemImage: "megaphone")
                    }
                }
            }
        }
        .navigationTitle("メニュー")
    }
}

/// カレンダーはまだアプリに入っていないので、Web 版を開く
struct CalendarWebTab: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        NavigationStack {
            ContentUnavailableView {
                Label("カレンダーは Web 版で見られます", systemImage: "calendar")
            } description: {
                Text("時間割・休講・予定は、課題リマインダーの Web 版にあります。")
            } actions: {
                if let url = model.services.session.serverURL?.appendingPathComponent("calendar") {
                    Link("Web 版のカレンダーを開く", destination: url)
                        .buttonStyle(.borderedProminent)
                }
            }
            .navigationTitle("カレンダー")
        }
    }
}
