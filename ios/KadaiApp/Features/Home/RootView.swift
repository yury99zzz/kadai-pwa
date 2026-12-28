import SwiftUI
import KadaiCore

struct RootView: View {
    @EnvironmentObject private var model: AppModel
    private var motion = MotionSettings()
    @State private var incoming: AppTab?
    @State private var entrance = HomeEntrance()
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver
    @Environment(\.scenePhase) private var phase
    /// 起動し直しても同じタブを開く。通知などの行き先がある時は、そちらを優先する（openPendingLink）
    @AppStorage("home.tab") private var tab = AppTab.assignments
    @AppStorage(Appearance.key) private var appearance = Appearance.dark
    @AppStorage("onboarding.notify.skipped") private var skippedNotify = false
    #if DEBUG
    @State private var showsWidgets = DemoMode.isOn && UserDefaults.standard.bool(forKey: "kadai-widgets")
    #endif

    var body: some View {
        Group {
            if model.loggedIn, let me = model.me, me.quizConsentRequired == true {
                QuizConsentView().id(me.id)
            } else if model.loggedIn && model.me?.canvasRequired == true {
                LinkGateView()
            } else if model.loggedIn && asksNotify {
                NotifyGateView { skippedNotify = true }
            } else if model.loggedIn {
                tabs
                    .tint(Theme.accent)
                    #if DEBUG
                    .fullScreenCover(isPresented: $showsWidgets) { DemoWidgetsView() }
                    #endif
                    .task {
                        await model.refreshNotificationStatus()
                        await model.syncIfStale()
                        TextbookPrefetcher.shared.start(model: model)
                    }
                    .onChange(of: model.canViewTextbooks) { _, allowed in
                        if !allowed { TextbookPrefetcher.shared.stop() }
                    }
                    .onChange(of: model.deepLink) { _, _ in openPendingLink() }
                    // 受験や入力の画面を閉じたら、待たせていた行き先を開く
                    .onChange(of: model.navigationHolds.isEmpty) { _, _ in openPendingLink() }
                    .onAppear { openPendingLink() }
            } else {
                LoginView()
            }
        }
        .toggleStyle(KadaiToggleStyle())
        .task {
            // 通知の許可を聞く画面に切り替わるかが分かってから決める
            await model.refreshNotificationStatus()
            let allowed = model.loggedIn && model.me?.quizConsentRequired != true && model.me?.canvasRequired != true && !asksNotify
                && tab == .assignments && model.deepLink == nil && model.pendingTarget == nil
                && !reduceMotion && !voiceOver && phase != .background
            await entrance.start(
                allowed: allowed,
                hasData: { !model.assignments.isEmpty },
                nearest: { AssignmentListBuilder.build(model.assignments, tab: .pending, now: Date()).upcoming.first?.id }
            )
        }
        .task(id: incoming) {
            guard incoming != nil else { return }
            do {
                try await Task.sleep(for: .milliseconds(90))
                withAnimation(motion.enabled ? HomeMotion.smooth(0.34) : nil) { incoming = nil }
            } catch {}
        }
        .onChange(of: phase) { _, new in if new == .background { entrance.finish() } }
        .onChange(of: reduceMotion || voiceOver) { _, enabled in if enabled { entrance.finish() } }
        .task { await model.refreshNotificationStatus() }
        .onAppear { Appearance.apply(appearance) }
        .onChange(of: appearance) { _, new in Appearance.apply(new) }
    }

    private var tabs: some View {
        TabView(selection: Binding(get: { tab }, set: { next in
            guard next != tab else { return }
            entrance.finish()
            incoming = motion.enabled ? next : nil
            tab = next
        })) {
            Tab("課題", systemImage: "list.clipboard", value: AppTab.assignments) {
                AssignmentListView(entrance: entrance)
                    .tabEntrance(motion.enabled && incoming == .assignments)
            }
            Tab("カレンダー", systemImage: "calendar", value: AppTab.calendar) {
                CalendarView()
                    .tabEntrance(motion.enabled && incoming == .calendar)
            }
            Tab("授業", systemImage: "graduationcap", value: AppTab.materials) {
                MaterialsRootView()
                    .tabEntrance(motion.enabled && incoming == .materials)
            }
            Tab("メニュー", systemImage: "line.3.horizontal", value: AppTab.menu) {
                MenuView()
                    .tabEntrance(motion.enabled && incoming == .menu)
            }
            // まだ開いていない「大学からのお知らせ」の数
            .badge(model.unreadNoticeIds.count)
        }
    }

    private var asksNotify: Bool {
        #if DEBUG
        if DemoMode.isOn { return false }
        #endif
        return model.notificationsUnasked && !skippedNotify
    }

    private func openPendingLink() {
        guard model.navigationHolds.isEmpty, let link = model.deepLink else { return }
        entrance.finish()
        let plan = RoutePlan(link, isAdmin: model.me?.isAdmin)
        incoming = nil
        tab = plan.tab
        if let target = plan.target { model.pendingTarget = target }
        model.deepLink = nil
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
        .task { await model.syncIfStale() }
    }
}

/// 通知の許可を聞く画面。許可するか「あとで」を選ぶと、先へ進む。
private struct NotifyGateView: View {
    @EnvironmentObject private var model: AppModel
    let onSkip: () -> Void

    var body: some View {
        // 大きい文字や横向きでも切れないように、送れるようにする
        ScrollView {
            explanation
                .frame(maxWidth: .infinity)
                .padding(24)
        }
        .defaultScrollAnchor(.center, for: .alignment)
        .safeAreaBar(edge: .bottom) { buttons }
        .background(Theme.bg.ignoresSafeArea())
    }

    private var explanation: some View {
        VStack(spacing: 16) {
            Image(systemName: "bell.badge")
                .font(.system(size: 56))
                .accessibilityHidden(true)
            Text("締切の前にお知らせします")
                .font(.title2.weight(.bold))
                .multilineTextAlignment(.center)
            Text("締切の前に、この iPhone へ知らせます。通知がオフのままだと、締切のお知らせは届きません。")
                .font(.subheadline)
                .foregroundStyle(Theme.muted)
                .multilineTextAlignment(.center)
            Text("あとからメニュー → 通知でも設定できます。")
                .font(.footnote)
                .foregroundStyle(Theme.muted)
                .multilineTextAlignment(.center)
        }
    }

    private var buttons: some View {
        VStack(spacing: 8) {
            Button {
                Task {
                    await model.allowNotifications()
                    await model.sync()
                }
            } label: {
                Text("次へ").frame(maxWidth: .infinity)
            }
            .buttonStyle(.kadaiPrimary)
            .controlSize(.large)
            Button("あとで", action: onSkip)
                .font(.footnote)
                .foregroundStyle(Theme.muted)
                .frame(minHeight: 44)
        }
        .padding(.horizontal, 24)
        .padding(.vertical, 8)
    }
}

private extension View {
    func tabEntrance(_ waiting: Bool) -> some View {
        offset(y: waiting ? 18 : 0).opacity(waiting ? 0 : 1)
    }
}
