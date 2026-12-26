import ActivityKit
import AppIntents
import Foundation
import KadaiCore

/// 締切のカウントダウン（ロック画面と Dynamic Island）。端末の中だけで始めて終える。
@MainActor
enum DeadlineActivity {
    static let autoKey = "live_activity_auto"
    /// 一度自動で出した課題。本人が消したものを、また出さないために覚えておく
    private static let startedKey = "live_activity_started"
    private static let window: TimeInterval = 3 * 3600

    /// ロック画面の表示はウィジェットの拡張が描く。署名の種類によっては拡張が外れるので、無い時は出さない
    static let isSupported: Bool = Bundle.main.builtInPlugInsURL.map {
        FileManager.default.fileExists(atPath: $0.appendingPathComponent("KadaiWidgets.appex").path)
    } ?? false

    static var auto: Bool { UserDefaults.standard.object(forKey: autoKey) as? Bool ?? true }

    private static var running: [Activity<DeadlineActivityAttributes>] {
        Activity<DeadlineActivityAttributes>.activities.filter { $0.activityState == .active || $0.activityState == .stale }
    }

    static func isShowing(_ id: String) -> Bool { running.contains { $0.attributes.assignmentId == id } }

    @discardableResult
    static func start(_ a: LocalAssignment) -> Bool {
        guard isSupported, let due = a.dueAt, due > Date(),
              ActivityAuthorizationInfo().areActivitiesEnabled, !isShowing(a.id) else { return false }
        let attributes = DeadlineActivityAttributes(assignmentId: a.id, title: a.title, courseName: a.courseName, dueAt: due)
        let state = DeadlineActivityAttributes.ContentState(statusText: "\(JSTFormat.full(due)) 締切")
        do {
            _ = try Activity.request(attributes: attributes, content: ActivityContent(state: state, staleDate: due))
            return true
        } catch {
            return false
        }
    }

    static func end(_ id: String) async {
        for activity in running where activity.attributes.assignmentId == id {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
    }

    static func endAll() async {
        for activity in running { await activity.end(nil, dismissalPolicy: .immediate) }
    }

    /// 提出済み・ミュート・締切を過ぎたものを消し、`startUrgent` なら締切まで3時間以内の未提出を出す
    static func update(assignments: [LocalAssignment], startUrgent: Bool) async {
        let now = Date()
        let pending = assignments.filter { $0.status == .pending && ($0.dueAt ?? .distantPast) > now }
        let ids = Set(pending.map(\.id))
        for activity in running where !ids.contains(activity.attributes.assignmentId) {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
        guard startUrgent else { return }
        var started = Set(UserDefaults.standard.stringArray(forKey: startedKey) ?? [])
        let urgent = pending.filter { ($0.dueAt ?? now) <= now.addingTimeInterval(window) && !started.contains($0.id) }
        for a in urgent.sorted(by: { ($0.dueAt ?? now) < ($1.dueAt ?? now) }).prefix(2) where start(a) {
            started.insert(a.id)
        }
        // 終わった課題の記録は残さない
        UserDefaults.standard.set(Array(started.intersection(ids)), forKey: startedKey)
    }
}

/// 「ショートカット」アプリの時刻のオートメーションに入れておくと、アプリを開かなくても出せる
struct StartUrgentLiveActivityIntent: LiveActivityIntent {
    static var title: LocalizedStringResource = "締切が近い課題を出す"
    static var description = IntentDescription("締切まで3時間以内の未提出の課題を、ロック画面にカウントダウンで出します。")

    @MainActor
    func perform() async throws -> some IntentResult {
        await AppModel.shared.sync()
        await DeadlineActivity.update(assignments: AppModel.shared.assignments, startUrgent: true)
        return .result()
    }
}

struct KadaiShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: StartUrgentLiveActivityIntent(),
            phrases: ["\(.applicationName)で締切が近い課題を出す"],
            shortTitle: "締切が近い課題を出す",
            systemImageName: "timer"
        )
    }
}
