import Foundation

/// カレンダーの日付の計算。日付はすべて日本時間の「YYYY-MM-DD」の文字列で扱う（Web 版の calendarDates.ts と同じ規則）。
public enum CalendarDates {
    public static let weekdayLabels = ["月", "火", "水", "木", "金", "土", "日"]

    /// 日大理工の1〜6限の始まり。7限以降や決まった時限のない補講には時刻を付けない
    private static let periodStarts = ["9:00", "10:55", "13:25", "15:20", "17:15", "19:05"]

    private static let utc: Calendar = {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        return c
    }()

    private static func parts(_ d: String) -> (year: Int, month: Int, day: Int) {
        let p = d.split(separator: "-").compactMap { Int($0) }
        return p.count == 3 ? (p[0], p[1], p[2]) : (2000, 1, 1)
    }

    private static func date(_ d: String) -> Date {
        let p = parts(d)
        return utc.date(from: DateComponents(year: p.year, month: p.month, day: p.day)) ?? Date(timeIntervalSince1970: 0)
    }

    private static func string(_ date: Date) -> String {
        let c = utc.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }

    public static func today(_ now: Date = Date()) -> String { DayAgenda.dayKey(now) }

    public static func add(_ d: String, days: Int) -> String {
        string(utc.date(byAdding: .day, value: days, to: date(d)) ?? date(d))
    }

    /// 月曜を 0 とした曜日
    public static func weekday(of d: String) -> Int {
        (utc.component(.weekday, from: date(d)) + 5) % 7
    }

    /// その日を含む週の月曜
    public static func monday(of d: String) -> String { add(d, days: -weekday(of: d)) }

    public static func monthStart(_ d: String) -> String {
        let p = parts(d)
        return String(format: "%04d-%02d-01", p.year, p.month)
    }

    public static func add(_ d: String, months: Int) -> String {
        let start = date(monthStart(d))
        return string(utc.date(byAdding: .month, value: months, to: start) ?? start)
    }

    /// 月表示のマスの範囲（月曜始まり。前後の月の日も含めて週単位）
    public static func monthGrid(_ d: String) -> (start: String, end: String) {
        let first = monthStart(d)
        let last = add(add(first, months: 1), days: -1)
        return (monday(of: first), add(monday(of: last), days: 6))
    }

    public static func days(from start: String, to end: String) -> [String] {
        var out: [String] = []
        var d = start
        while d <= end, out.count < 400 {
            out.append(d)
            d = add(d, days: 1)
        }
        return out
    }

    public static func year(_ d: String) -> Int { parts(d).year }
    public static func month(_ d: String) -> Int { parts(d).month }
    public static func day(_ d: String) -> Int { parts(d).day }

    /// 「12月11日（金）」
    public static func title(_ d: String) -> String {
        "\(month(d))月\(day(d))日（\(weekdayLabels[weekday(of: d)])）"
    }

    /// 「12/11」
    public static func short(_ d: String) -> String { "\(month(d))/\(day(d))" }

    /// 週の時間割に出す曜日の列（0＝月）。土日は授業がある時だけ
    public static func weekColumns(_ classCounts: [Int]) -> [Int] {
        (0..<7).filter { $0 < 5 || ($0 < classCounts.count && classCounts[$0] > 0) }
    }

    /// 週の時間割に出す時限。4限までは必ず、その先は授業がある所までだけ。時限のない補講（0）は最後の行に
    public static func weekPeriods(_ used: [Int]) -> [(no: Int, start: String)] {
        let last = max(4, used.max() ?? 0)
        var rows = (1...last).map { (no: $0, start: $0 <= periodStarts.count ? periodStarts[$0 - 1] : "") }
        if used.contains(0) { rows.append((no: 0, start: "")) }
        return rows
    }

    /// 画面に出す授業名。末尾の「(4Q)」を落とす
    public static func shortName(_ name: String) -> String {
        name.replacingOccurrences(of: #"\([1-4]Q\)$"#, with: "", options: .regularExpression)
    }
}

/// その日の、シラバスの試験の目安。2限続きなど同じ回のコマは1つにまとめる
public struct ExamHintGroup: Equatable, Sendable {
    public var first: CalendarClass
    public var periods: [Int]
    public var start: String
    public var end: String

    public static func groups(_ day: CalendarDay) -> [ExamHintGroup] {
        var out: [ExamHintGroup] = []
        for c in day.classes {
            guard c.examHint != nil, c.status == "normal", c.examLesson != nil else { continue }
            if let i = out.firstIndex(where: { $0.first.courseId == c.courseId && $0.first.examLesson == c.examLesson }) {
                out[i].periods.append(c.periodNo)
                if minutes(c.end) > minutes(out[i].end) { out[i].end = c.end }
            } else {
                out.append(ExamHintGroup(first: c, periods: [c.periodNo], start: c.start, end: c.end))
            }
        }
        return out
    }

    private static func minutes(_ text: String) -> Int {
        let p = text.split(separator: ":").compactMap { Int($0) }
        return p.count >= 2 ? p[0] * 60 + p[1] : 0
    }

    /// "9:00" → "09:00"（予定の時刻の形）
    public static func pad(_ time: String) -> String { time.count == 4 ? "0\(time)" : time }
}
