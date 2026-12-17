import Foundation

public enum AssignmentTab: String, Sendable, CaseIterable {
    case pending, done, muted

    var status: AssignmentStatus {
        switch self {
        case .pending: return .pending
        case .done: return .done
        case .muted: return .muted
        }
    }
}

/// 残り時間での色分け（frontend/src/time.ts の urgency と同じ。24 時間以内＝赤、3 日以内＝黄）。
public enum Urgency: Sendable, Equatable {
    case overdue, soon, near, normal, none

    public static func of(dueAt: Date?, now: Date) -> Urgency {
        guard let dueAt else { return .none }
        let diff = dueAt.timeIntervalSince(now)
        if diff <= 0 { return .overdue }
        let hours = diff / 3600
        if hours <= 24 { return .soon }
        if hours <= 72 { return .near }
        return .normal
    }
}

public struct AssignmentSections: Sendable, Equatable {
    /// メインの一覧
    public var upcoming: [LocalAssignment]
    /// 「締切を過ぎた未提出」（未提出タブだけ。今の Q のもの）
    public var overdue: [LocalAssignment]
    /// 「過去のQの…」の折りたたみ
    public var past: [LocalAssignment]
    public var pastLabel: String
}

/// 課題一覧の並び順と折りたたみ。frontend/src/pages/HomePage.tsx と backend の list_assignments と同じ規則。
/// `now` を引数で受け取るので、時刻を固定してテストできる。
public enum AssignmentListBuilder {
    public static func build(_ all: [LocalAssignment], tab: AssignmentTab, now: Date) -> AssignmentSections {
        // サーバーの並び：締切が近い順（締切なしは末尾）。提出済みは「締切のある分を新しい順 → 締切なし」
        let filtered = all.filter { $0.status == tab.status }
        let dated = filtered.filter { $0.dueAt != nil }.sorted(by: dueAscending)
        let undated = filtered.filter { $0.dueAt == nil }.sorted { $0.id < $1.id }
        let base: [LocalAssignment] = tab == .done ? dated.reversed() + undated : dated + undated

        func isOverdue(_ a: LocalAssignment) -> Bool {
            tab == .pending && Urgency.of(dueAt: a.dueAt, now: now) == .overdue
        }

        let upcoming = base.filter { !isOverdue($0) && !(tab != .pending && $0.isPast) }
        // 新しく過ぎたものを上に（サーバーは古い順なので逆にする）
        let overdue = Array(base.filter { isOverdue($0) && !$0.isPast }.reversed())
        let past = Array(base.filter { $0.isPast && (tab != .pending || isOverdue($0)) }.reversed())
        let label: String
        switch tab {
        case .pending: label = "過去のQの未提出"
        case .done: label = "過去のQの提出済み"
        case .muted: label = "過去のQのミュート"
        }
        return AssignmentSections(upcoming: upcoming, overdue: overdue, past: past, pastLabel: label)
    }

    private static func dueAscending(_ a: LocalAssignment, _ b: LocalAssignment) -> Bool {
        if a.dueAt! != b.dueAt! { return a.dueAt! < b.dueAt! }
        return a.id < b.id
    }
}

/// 日時の表示（常に日本時間）。
public enum JSTFormat {
    private static let weekdays = ["日", "月", "火", "水", "木", "金", "土"]

    /// 「12/17」「木」「13:25」
    public static func dueParts(_ date: Date) -> (date: String, weekday: String, time: String) {
        let c = KadaiDate.jst.dateComponents([.month, .day, .weekday, .hour, .minute], from: date)
        return (
            String(format: "%02d/%02d", c.month ?? 0, c.day ?? 0),
            weekdays[((c.weekday ?? 1) - 1) % 7],
            String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
        )
    }

    /// 「あと3時間20分」。過ぎていれば「締切を過ぎています」。
    public static func remainingText(_ due: Date?, now: Date) -> String {
        guard let due else { return "" }
        let diff = due.timeIntervalSince(now)
        if diff <= 0 { return "締切を過ぎています" }
        let minutes = Int(diff / 60)
        let days = minutes / (60 * 24)
        let hours = (minutes % (60 * 24)) / 60
        let mins = minutes % 60
        if days > 0 { return "あと\(days)日\(hours)時間" }
        if hours > 0 { return "あと\(hours)時間\(mins)分" }
        return "あと\(mins)分"
    }

    /// 「あと12日」「あと5時間」「期限切れ」
    public static func daysLeftText(_ due: Date, now: Date) -> String {
        let diff = due.timeIntervalSince(now)
        if diff <= 0 { return "期限切れ" }
        let days = Int(diff / 86_400)
        if days >= 1 { return "あと\(days)日" }
        return "あと\(max(1, Int(diff / 3600)))時間"
    }
}
