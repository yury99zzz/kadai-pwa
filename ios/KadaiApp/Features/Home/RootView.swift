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
                    PlaceholderTab(title: "カレンダー", note: "週表示・月表示・時間割は Step I-6 で入ります。")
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
            Section("これから") {
                Label("大学からのお知らせ（Step I-6）", systemImage: "megaphone").foregroundStyle(.secondary)
                Label("せーので席決め（Step I-8）", systemImage: "chair").foregroundStyle(.secondary)
            }
        }
        .navigationTitle("メニュー")
    }
}

struct PlaceholderTab: View {
    let title: String
    let note: String

    var body: some View {
        NavigationStack {
            ContentUnavailableView(title, systemImage: "hammer", description: Text(note))
                .navigationTitle(title)
        }
    }
}
