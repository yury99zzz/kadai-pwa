import Foundation

/// 締切のカウントダウン（Live Activity）を、どの課題に出すかの判断。
public enum DeadlineCountdown {
    /// 自動とショートカットで出すのは、締切までこの時間の課題
    public static let autoWindow: TimeInterval = 3 * 3600
    /// Live Activity が動き続けられるのは8時間まで。手動でも、それより先の締切には出さない
    public static let maxDuration: TimeInterval = 8 * 3600
    public static let maxCount = 2

    public static func canStart(due: Date?, now: Date) -> Bool {
        guard let due else { return false }
        let rem = due.timeIntervalSince(now)
        return rem > 0 && rem <= maxDuration
    }

    /// ロック画面に残してよい課題（未提出で、締切がまだ先）。ほかの表示は消す
    public static func stillOpen(_ assignments: [LocalAssignment], now: Date) -> [LocalAssignment] {
        assignments.filter { $0.status == .pending && ($0.dueAt ?? .distantPast) > now }
    }

    /// 締切まで3時間以内の未提出（近い順に2件まで）。`excluding` は出さない課題
    public static func urgent(_ assignments: [LocalAssignment], now: Date, excluding: Set<String>) -> [LocalAssignment] {
        let limit = now.addingTimeInterval(autoWindow)
        let targets = assignments.filter { a in
            guard a.status == .pending, let due = a.dueAt else { return false }
            return due > now && due <= limit && !excluding.contains(a.id)
        }
        return Array(targets.sorted { ($0.dueAt ?? now) < ($1.dueAt ?? now) }.prefix(maxCount))
    }

    /// ショートカットや Siri に返す言葉（出せた課題の分）
    public static func shownMessage(_ shown: [LocalAssignment], now: Date) -> String {
        guard let first = shown.first else { return "3時間以内に締切の課題はありません。" }
        let more = shown.count > 1 ? "ほか\(shown.count - 1)件もあります。" : ""
        return "「\(first.title)」の締切は\(WidgetText.due(first.dueAt, now: now))です。ロック画面に出しました。\(more)"
    }
}
