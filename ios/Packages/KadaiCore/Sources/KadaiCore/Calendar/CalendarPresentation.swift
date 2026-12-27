import Foundation

/// カレンダーの見た目と読み上げの言葉。
public enum CalendarPresentation {
    /// 週・Q の時間割の 1 コマの読み上げ。升目の位置でしか分からない曜日と時限を先に言う。
    /// `weekday` は「月」など。空なら曜日は言わない。
    public static func lessonLabel(
        weekday: String, period: Int, name: String, rooms: String,
        certain: Bool = true, cancelled: Bool = false, makeup: Bool = false,
        roomChanged: Bool = false, hint: Bool = false, notes: [String] = []
    ) -> String {
        let periodText = period == 0 ? "時限なし" : "\(period)限"
        var parts = [weekday.isEmpty ? periodText : "\(weekday)曜 \(periodText)", CalendarDates.shortName(name)]
        if cancelled { parts.append("休講") }
        if makeup { parts.append("補講") }
        if !cancelled {
            if roomChanged { parts.append("教室変更") }
            if !rooms.isEmpty { parts.append(certain ? "教室 \(rooms)" : "教室の候補 \(rooms)") }
        }
        if hint { parts.append("試験の可能性") }
        parts.append(contentsOf: notes)
        return parts.joined(separator: "、")
    }

    /// 月表示のマスに出す短い文。授業がない日は、理由を必ず出す（色の違いだけに頼らない）。
    public static func monthNote(_ day: CalendarDay?) -> String? {
        guard let day else { return nil }
        if day.status == "no_class" { return day.holiday ?? day.label ?? "授業なし" }
        return day.holiday ?? day.events.first
    }

    /// 月表示のマスの読み上げ。大事な順に並べる。
    public static func monthCellLabel(date: String, day: CalendarDay?, isToday: Bool) -> String {
        var parts = [CalendarDates.title(date)]
        if isToday { parts.append("今日") }
        guard let day else { return parts.joined(separator: "、") }
        if let holiday = day.holiday { parts.append(holiday) }
        parts.append(day.statusText)
        parts.append(contentsOf: day.events)
        if day.classes.contains(where: \.hasHint) { parts.append("試験の可能性") }
        if !day.items.isEmpty { parts.append("予定 " + day.items.map(\.title).joined(separator: "、")) }
        let pending = day.deadlines.filter { !$0.done }.count
        let done = day.deadlines.count - pending
        if pending > 0 { parts.append("未提出の締切\(pending)件") }
        if done > 0 { parts.append("提出済みの締切\(done)件") }
        return parts.joined(separator: "、")
    }

    /// 週の期間の短い見出し（「12/21〜12/27」）
    public static func weekTitle(start: String, end: String) -> String {
        "\(CalendarDates.short(start))〜\(CalendarDates.short(end))"
    }

    /// 横に払った量から、前後どちらへ送るか。縦のスクロールと取り違えないように、横がはっきり長い時だけ。
    public static func swipeStep(dx: Double, dy: Double) -> Int? {
        guard abs(dx) >= 60, abs(dx) > abs(dy) * 1.5 else { return nil }
        return dx < 0 ? 1 : -1
    }
}
