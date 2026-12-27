import Foundation

/// 画面に出している内容が、いつ取ったものか。
public enum Freshness {
    /// 失敗の表示がなくても、これより古ければ時刻を添える
    public static let staleAfter: TimeInterval = 6 * 3600

    /// 「今日 09:30 の内容」「12/26 17:00 の内容」
    public static func asOf(_ date: Date, now: Date) -> String {
        let p = JSTFormat.dueParts(date)
        let day = DayAgenda.dayKey(date) == DayAgenda.dayKey(now) ? "今日" : p.date
        return "\(day) \(p.time) の内容"
    }

    /// 課題の一覧に添える文。出さない時は nil。
    public static func note(lastSyncedAt: Date?, now: Date, hasProblem: Bool) -> String? {
        guard let lastSyncedAt else { return nil }
        guard hasProblem || now.timeIntervalSince(lastSyncedAt) >= staleAfter else { return nil }
        return "\(asOf(lastSyncedAt, now: now))を表示しています"
    }
}
