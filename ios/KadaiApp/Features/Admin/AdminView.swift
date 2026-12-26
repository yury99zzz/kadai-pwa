import KadaiCore
import LocalAuthentication
import SwiftUI

/// 運用者の管理画面。開く時に Face ID（なければパスコード）で確かめ、アプリを離れたら掛け直す。
struct AdminView: View {
    enum Tab: String, CaseIterable, Identifiable {
        case status = "状況", courses = "コース", users = "メンバー", invites = "招待", calendar = "授業日程"
        var id: String { rawValue }
    }

    @AppStorage("admin_lock") private var usesLock = true
    @Environment(\.scenePhase) private var scenePhase
    @State private var unlocked = false
    @State private var lockError: String?
    @State private var tab: Tab = .status

    private var skipsLock: Bool {
        #if DEBUG
        if DemoMode.isOn { return true }
        #endif
        return !usesLock
    }

    var body: some View {
        Group {
            if unlocked || skipsLock {
                VStack(spacing: 0) {
                    Picker("表示", selection: $tab) {
                        ForEach(Tab.allCases) { Text($0.rawValue).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
                    switch tab {
                    case .status: AdminStatusList(usesLock: $usesLock)
                    case .courses: AdminCoursesList()
                    case .users: AdminUsersList()
                    case .invites: AdminInvitesList()
                    case .calendar: AdminCalendarList()
                    }
                }
                .background(Theme.bg)
                .onAppear { unlocked = true }
            } else {
                VStack(spacing: 16) {
                    Image(systemName: "lock.shield").font(.largeTitle).foregroundStyle(Theme.accent)
                    Text(lockError ?? "管理画面はロックされています").font(.subheadline).foregroundStyle(Theme.muted)
                    Button("ロックを解除する") { Task { await unlock() } }.buttonStyle(.kadaiPrimary)
                }
                .padding(32)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Theme.bg)
                // 裏にある間は聞かず、戻ってきた時に聞く
                .task(id: scenePhase) {
                    if scenePhase == .active && lockError == nil { await unlock() }
                }
            }
        }
        .navigationTitle("管理")
        .navigationBarTitleDisplayMode(.inline)
        .onChange(of: scenePhase) { _, phase in
            if phase == .background { unlocked = false }
        }
    }

    private func unlock() async {
        let context = LAContext()
        var error: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) else {
            // パスコードを設定していない端末では掛けられない
            unlocked = true
            return
        }
        do {
            unlocked = try await context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "運用者の管理画面を開きます")
            lockError = nil
        } catch {
            lockError = "確認できませんでした"
        }
    }
}

/// 読み込み・失敗の出し方をそろえた、管理画面の一覧
struct AdminList<Content: View>: View {
    let ready: Bool
    let error: String?
    let reload: () async -> Void
    @ViewBuilder let content: Content

    var body: some View {
        List {
            if let error {
                Section {
                    Text(error).font(.footnote).foregroundStyle(Theme.dangerRed)
                }
                .kadaiRow()
            }
            if ready {
                content
            } else if error == nil {
                ProgressView().frame(maxWidth: .infinity).listRowBackground(Color.clear)
            }
        }
        .kadaiList()
        .tint(Theme.accent)
        .scrollDismissesKeyboard(.interactively)
        .refreshable { await reload() }
        .task { await reload() }
    }
}

/// 項目名と値の1行
struct AdminRow: View {
    let label: String
    let value: String
    var isError = false

    init(_ label: String, _ value: String, isError: Bool = false) {
        self.label = label
        self.value = value
        self.isError = isError
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(label).font(.subheadline).foregroundStyle(Theme.muted)
            Spacer(minLength: 8)
            Text(value)
                .font(.subheadline)
                .foregroundStyle(isError ? Theme.dangerRed : Color.primary)
                .multilineTextAlignment(.trailing)
                .monospacedDigit()
        }
        .accessibilityElement(children: .combine)
    }
}
