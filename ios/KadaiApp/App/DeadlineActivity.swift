import ActivityKit
import AppIntents
import Foundation
import KadaiCore

/// カウントダウンを出そうとした結果
enum CountdownStart: Equatable {
    case shown, unsupported, disabled, outOfRange, failed

    /// 出せなかった理由
    var message: String {
        switch self {
        case .shown: return "ロック画面に出しました。"
        case .unsupported: return "この版ではロック画面の表示を使えません。"
        case .disabled: return "iPhone の「設定」で、このアプリのライブアクティビティをオンにしてください。"
        case .outOfRange: return "ロック画面に出せるのは、締切まで8時間以内の課題です。"
        case .failed: return "ロック画面に出せませんでした。出ている表示を消してから、もう一度試してください。"
        }
    }
}

/// 締切のカウントダウン（ロック画面と Dynamic Island）。端末の中だけで始めて終える。
@MainActor
enum DeadlineActivity {
    static let autoKey = "live_activity_auto"
    /// 一度自動で出した課題。本人が消したものを、また出さないために覚えておく
    private static let startedKey = "live_activity_started"

    /// ロック画面の表示はウィジェットの拡張が描く。署名の種類によっては拡張が外れるので、無い時は出さない
    static let isSupported: Bool = Bundle.main.builtInPlugInsURL.map {
        FileManager.default.fileExists(atPath: $0.appendingPathComponent("KadaiWidgets.appex").path)
    } ?? false

    static var auto: Bool { UserDefaults.standard.object(forKey: autoKey) as? Bool ?? true }

    private static var running: [Activity<DeadlineActivityAttributes>] {
        Activity<DeadlineActivityAttributes>.activities.filter { $0.activityState == .active || $0.activityState == .stale }
    }

    static func isShowing(_ id: String) -> Bool { running.contains { $0.attributes.assignmentId == id } }

    static func start(_ a: LocalAssignment) -> CountdownStart {
        guard isSupported else { return .unsupported }
        guard ActivityAuthorizationInfo().areActivitiesEnabled else { return .disabled }
        if isShowing(a.id) { return .shown }
        guard let due = a.dueAt, DeadlineCountdown.canStart(due: due, now: Date()) else { return .outOfRange }
        let attributes = DeadlineActivityAttributes(assignmentId: a.id, title: a.title, courseName: a.courseName, dueAt: due)
        let state = DeadlineActivityAttributes.ContentState(statusText: "\(JSTFormat.full(due)) 締切")
        do {
            _ = try Activity.request(attributes: attributes, content: ActivityContent(state: state, staleDate: due))
            return .shown
        } catch {
            return .failed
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
        var started = startedIDs
        for a in DeadlineCountdown.urgent(pending, now: now, excluding: started) where start(a) == .shown {
            started.insert(a.id)
        }
        // 終わった課題の記録は残さない
        startedIDs = started.intersection(ids)
    }

    private static var startedIDs: Set<String> {
        get { Set(UserDefaults.standard.stringArray(forKey: startedKey) ?? []) }
        set { UserDefaults.standard.set(Array(newValue), forKey: startedKey) }
    }

    /// 本人がショートカットや Siri で頼んだ時。前に自動で出して消した課題も出し、結果を言葉で返す
    static func showUrgent(_ assignments: [LocalAssignment]) async -> String {
        await update(assignments: assignments, startUrgent: false)
        let now = Date()
        let targets = DeadlineCountdown.urgent(assignments, now: now, excluding: [])
        var shown: [LocalAssignment] = []
        var problem: CountdownStart?
        for a in targets {
            let result = start(a)
            if result == .shown {
                shown.append(a)
            } else {
                problem = result
            }
        }
        startedIDs = startedIDs.union(shown.map(\.id))
        if shown.isEmpty, let problem { return problem.message }
        return DeadlineCountdown.shownMessage(shown, now: now)
    }
}

/// 「ショートカット」アプリの時刻のオートメーションに入れておくと、アプリを開かなくても出せる
struct StartUrgentLiveActivityIntent: LiveActivityIntent {
    static var title: LocalizedStringResource = "締切が近い課題を出す"
    static var description = IntentDescription("締切まで3時間以内の未提出の課題を、ロック画面にカウントダウンで出します。")

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        let message = await Self.run()
        return .result(dialog: IntentDialog(stringLiteral: message))
    }

    @MainActor
    private static func run() async -> String {
        // 署名で拡張が外れた版では、成功したように見せない
        guard DeadlineActivity.isSupported else { return CountdownStart.unsupported.message }
        let model = AppModel.shared
        await model.sync()
        guard model.loggedIn else { return "アプリを開いてログインしてください。" }
        let message = await DeadlineActivity.showUrgent(model.assignments)
        let isFresh = model.lastSyncedAt.map { Date().timeIntervalSince($0) < 5 * 60 } ?? false
        return isFresh ? message : "\(message)最新の内容は確認できませんでした。"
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
