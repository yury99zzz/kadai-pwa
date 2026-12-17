import Foundation

/// 深夜保留の判定。backend/app/jobs/notify.py の in_quiet_hours / quiet_end_at / must_send_during_quiet と同じ規則
/// （時刻は常に日本時間。端末のタイムゾーンは使わない）。
public enum QuietHours {
    /// 日本時間で深夜の時間帯か。開始と終了が同じなら深夜なし。
    public static func isQuiet(_ date: Date, start: Int, end: Int) -> Bool {
        if start == end { return false }
        let hour = KadaiDate.jst.component(.hour, from: date)
        if start < end { return start <= hour && hour < end }
        return hour >= start || hour < end
    }

    /// 今の深夜時間帯が終わる時刻（日本時間の end 時）。
    public static func endAt(_ date: Date, end: Int) -> Date {
        let cal = KadaiDate.jst
        var comps = cal.dateComponents([.year, .month, .day], from: date)
        comps.hour = end
        comps.minute = 0
        comps.second = 0
        var result = cal.date(from: comps) ?? date
        if result <= date {
            result = cal.date(byAdding: .day, value: 1, to: result) ?? result.addingTimeInterval(86_400)
        }
        return result
    }

    /// 保留すると締切に間に合わなくなる通知か（深夜が明ける前に締切が来る）。
    public static func mustSendDuringQuiet(_ date: Date, dueAt: Date?, end: Int) -> Bool {
        guard let dueAt else { return false }
        return dueAt <= endAt(date, end: end)
    }
}
