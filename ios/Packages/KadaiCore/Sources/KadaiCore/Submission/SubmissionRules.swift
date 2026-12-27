import Foundation

/// アプリと共有拡張の提出の流れで、同じでなければならない判断と言葉。
public enum SubmissionRules {
    public static let overdueWarning = "この課題は締切を過ぎています。"

    /// 学生番号の入力は、半角数字の 5 桁までにする
    public static func sanitizeStudentNumber(_ input: String) -> String {
        String(input.filter { $0.isASCII && $0.isNumber }.prefix(5))
    }

    /// 公開前なら、すぐには出せず予約になる
    public static func isLocked(unlockAt: Date?, now: Date) -> Bool {
        guard let unlockAt else { return false }
        return unlockAt > now
    }

    public static func isOverdue(dueAt: Date?, now: Date) -> Bool {
        guard let dueAt else { return false }
        return dueAt <= now
    }

    /// 予約した時に実際に出る時刻の言い方（公開の 5 秒後）
    public static func scheduledTimeText(unlockAt: Date?) -> String {
        guard let unlockAt else { return "公開時刻" }
        let p = JSTFormat.dueParts(unlockAt.addingTimeInterval(5))
        return "\(p.date)(\(p.weekday)) \(p.time)"
    }
}
