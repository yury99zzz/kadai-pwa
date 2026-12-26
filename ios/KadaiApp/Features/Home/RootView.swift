import SwiftUI
import KadaiCore

struct RootView: View {
    @EnvironmentObject private var model: AppModel
    @State private var tab = 0
    @AppStorage(Appearance.key) private var appearance = Appearance.dark
    @AppStorage("onboarding.notify.skipped") private var skippedNotify = false
    #if DEBUG
    @State private var showsWidgets = DemoMode.isOn && UserDefaults.standard.bool(forKey: "kadai-widgets")
    #endif

    var body: some View {
        Group {
            if model.loggedIn && model.me?.canvasRequired == true {
                LinkGateView()
            } else if model.loggedIn && asksNotify {
                NotifyGateView { skippedNotify = true }
            } else if model.loggedIn {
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
                    TextbookPrefetcher.shared.start(services: model.services)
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
        .task { await model.refreshNotificationStatus() }
        .onAppear { Appearance.apply(appearance) }
        .onChange(of: appearance) { _, new in Appearance.apply(new) }
    }

    private var asksNotify: Bool {
        #if DEBUG
        if DemoMode.isOn { return false }
        #endif
        return model.notificationsUnasked && !skippedNotify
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
        case .materials, .courses:
            // 受講コースは自動で決まる（前の版のコース選択へのリンクは授業タブへ）
            tab = 2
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

/// Canvas と連携するまで出す画面。授業・課題の画面は、連携してから使える。
private struct LinkGateView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        NavigationStack {
            CanvasSettingsView()
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        NavigationLink("アカウント") { AccountSettingsView() }
                    }
                }
        }
        .tint(Theme.accent)
        // ほかの端末や Web で連携した時は、同期で切り替わる
        .task { await model.sync() }
    }
}

/// 通知の許可を聞く画面。許可するか「あとで」を選ぶと、先へ進む。
private struct NotifyGateView: View {
    @EnvironmentObject private var model: AppModel
    let onSkip: () -> Void

    var body: some View {
        VStack(spacing: 16) {
            Spacer()
            Image(systemName: "bell.badge").font(.system(size: 56))
            Text("通知を許可してください").font(.title2.weight(.bold))
            Text("締切の前に、この iPhone へ知らせます。許可しないと、締切のお知らせは届きません。")
                .font(.subheadline)
                .foregroundStyle(Theme.muted)
                .multilineTextAlignment(.center)
            Spacer()
            Button {
                Task {
                    await model.allowNotifications()
                    await model.sync()
                }
            } label: {
                Text("通知を許可する").frame(maxWidth: .infinity)
            }
            .buttonStyle(.kadaiPrimary)
            Button("あとで", action: onSkip)
                .font(.footnote)
                .foregroundStyle(Theme.muted)
                .frame(minHeight: 44)
        }
        .padding(24)
        .background(Theme.bg.ignoresSafeArea())
    }
}
