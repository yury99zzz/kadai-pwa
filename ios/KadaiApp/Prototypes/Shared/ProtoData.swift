#if DEBUG
import Foundation
import Observation

/// デザイン比較の試作（Prototypes/A〜E）が共通で使うダミーデータ。
/// 本番の画面・サーバー・保存領域には触れない。中身は DemoMode の見本と同じにしてある
/// （今のデザインと同じ条件で比べるため）。状態の変更は起動している間だけ覚える。

struct ProtoCourse: Identifiable, Hashable {
    let id: Int
    let name: String
    /// 「構造力学」のような短い名前
    let short: String
    let room: String
    /// 曜日時限（「月3・木3」）
    let slot: String
}

enum ProtoStatus: String, Hashable {
    case pending, done, muted
}

enum ProtoFilter: String, CaseIterable, Identifiable, Hashable {
    case pending, done, muted

    var id: String { rawValue }
    var label: String {
        switch self {
        case .pending: return "未提出"
        case .done: return "提出済み"
        case .muted: return "ミュート"
        }
    }
}

/// 締切の近さ。24 時間以内＝soon、3 日以内＝near
enum ProtoUrgency: Hashable {
    case overdue, soon, near, normal, none
}

struct ProtoTask: Identifiable, Hashable {
    let id: String
    let courseID: Int
    let title: String
    let due: Date?
    var status: ProtoStatus
    let isQuiz: Bool
    /// 説明の段落
    let paragraphs: [String]
    /// 説明の箇条書き
    let bullets: [String]
    let hasForm: Bool
    /// 前のクォーターのもの
    let isPastTerm: Bool
}

struct ProtoLesson: Identifiable, Hashable {
    var id: String { "\(courseID)-\(period)" }
    let courseID: Int
    let period: Int
    let start: String
    let end: String
    let room: String
    var cancelled = false
    var roomChanged = false
    var note: String? = nil
}

struct ProtoEvent: Identifiable, Hashable {
    let id: Int
    let title: String
    let start: String?
    let end: String?
    let place: String
    /// 「中間テスト」「班」「個人」など
    let tag: String
}

enum ProtoScreen: String {
    case list, detail, calendar
}

/// 自動再生（動画の撮影）で、試作の画面に送る操作。
/// 受け取った側は、指で押した時と同じ処理（同じ動き）を呼ぶ。
enum ProtoAction: Equatable {
    case showList
    case showCalendar
    case openDetail(String)
    case closeDetail
    case toggleDone(String)
    case setFilter(ProtoFilter)
    /// 今日から何日後を選ぶか
    case selectDay(Int)
    /// 今の画面を下へ送る（true）・上へ戻す（false）
    case scroll(toBottom: Bool)
}

struct ProtoCommand: Equatable {
    let serial: Int
    let action: ProtoAction
}

@Observable
final class ProtoStore {
    private(set) var tasks: [ProtoTask]
    let courses: [ProtoCourse]
    /// 自動再生の命令。`.onChange(of: store.command)` で受け取る
    var command: ProtoCommand?
    /// 起動した時刻。残り時間の計算の基準
    let now: Date
    static let calendar: Calendar = {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        c.locale = Locale(identifier: "ja_JP")
        c.firstWeekday = 2
        return c
    }()

    init(now: Date = Date()) {
        self.now = now
        courses = [
            ProtoCourse(id: 101, name: "構造力学及び演習Ⅱ", short: "構造力学", room: "39号館301", slot: "月3・木3"),
            ProtoCourse(id: 102, name: "測量学", short: "測量学", room: "5号館201", slot: "火1・火2"),
            ProtoCourse(id: 103, name: "英語コミュニケーション", short: "英語", room: "7号館402 または 7号館403", slot: "水2"),
            ProtoCourse(id: 104, name: "基礎物理学", short: "基礎物理", room: "2号館101", slot: "金2"),
        ]
        tasks = ProtoStore.seed(now: now)
    }

    func reset() {
        tasks = ProtoStore.seed(now: now)
        command = nil
    }

    // MARK: - 読み取り

    func course(_ id: Int) -> ProtoCourse { courses.first { $0.id == id } ?? courses[0] }

    func task(_ id: String) -> ProtoTask? { tasks.first { $0.id == id } }

    /// 区分ごとの課題（今のクォーター）。締切の早い順、締切なしは最後
    func tasks(_ filter: ProtoFilter) -> [ProtoTask] {
        tasks
            .filter { $0.status.rawValue == filter.rawValue && !$0.isPastTerm }
            .sorted { ($0.due ?? .distantFuture) < ($1.due ?? .distantFuture) }
    }

    /// これから締切の未提出（締切なしを含む）
    var upcoming: [ProtoTask] {
        tasks(.pending).filter { ($0.due ?? .distantFuture) >= now }
    }

    /// 締切を過ぎた未提出
    var overdue: [ProtoTask] {
        tasks(.pending).filter { ($0.due ?? .distantFuture) < now }
    }

    var next: ProtoTask? { upcoming.first { $0.due != nil } }

    func urgency(_ task: ProtoTask) -> ProtoUrgency {
        guard let due = task.due else { return .none }
        if task.status == .done { return .normal }
        let left = due.timeIntervalSince(now)
        if left < 0 { return .overdue }
        if left <= 24 * 3600 { return .soon }
        if left <= 72 * 3600 { return .near }
        return .normal
    }

    /// 0（締切まで 1 週間以上）〜1（締切の時刻）。リングや帯の長さに使う
    func pressure(_ task: ProtoTask) -> Double {
        guard let due = task.due else { return 0 }
        let week = 7.0 * 24 * 3600
        return min(1, max(0, 1 - due.timeIntervalSince(now) / week))
    }

    // MARK: - 変更

    func setStatus(_ status: ProtoStatus, for id: String) {
        guard let i = tasks.firstIndex(where: { $0.id == id }) else { return }
        tasks[i].status = status
    }

    func toggleDone(_ id: String) {
        guard let t = task(id) else { return }
        setStatus(t.status == .done ? .pending : .done, for: id)
    }

    func toggleMute(_ id: String) {
        guard let t = task(id) else { return }
        setStatus(t.status == .muted ? .pending : .muted, for: id)
    }

    // MARK: - 日付

    var today: Date { Self.calendar.startOfDay(for: now) }

    func day(_ offset: Int) -> Date { Self.calendar.date(byAdding: .day, value: offset, to: today)! }

    func isSameDay(_ a: Date, _ b: Date) -> Bool { Self.calendar.isDate(a, inSameDayAs: b) }

    /// その日を含む週（月曜から 7 日）
    func week(containing date: Date) -> [Date] {
        let cal = Self.calendar
        let start = cal.dateInterval(of: .weekOfYear, for: date)!.start
        return (0..<7).map { cal.date(byAdding: .day, value: $0, to: start)! }
    }

    /// その月の表示に使う 6 週分（月曜はじまり）
    func monthGrid(containing date: Date) -> [Date] {
        let cal = Self.calendar
        let first = cal.dateInterval(of: .month, for: date)!.start
        let start = cal.dateInterval(of: .weekOfYear, for: first)!.start
        return (0..<42).map { cal.date(byAdding: .day, value: $0, to: start)! }
    }

    func holiday(on date: Date) -> String? { isSameDay(date, day(5)) ? "元日" : nil }

    func lessons(on date: Date) -> [ProtoLesson] {
        if isSameDay(date, today) {
            return [
                ProtoLesson(courseID: 101, period: 5, start: "17:15", end: "18:55", room: "39号館202", roomChanged: true),
                ProtoLesson(courseID: 102, period: 6, start: "19:05", end: "20:45", room: "", cancelled: true, note: "担当教員の出張のため"),
            ]
        }
        if holiday(on: date) != nil { return [] }
        // 日曜=1 … 土曜=7
        switch Self.calendar.component(.weekday, from: date) {
        case 2, 5: return [ProtoLesson(courseID: 101, period: 3, start: "13:25", end: "15:05", room: "39号館301", note: "第14回 授業内試験")]
        case 3: return [
            ProtoLesson(courseID: 102, period: 1, start: "9:00", end: "10:40", room: "5号館201"),
            ProtoLesson(courseID: 102, period: 2, start: "10:55", end: "12:35", room: "5号館201"),
        ]
        case 4: return [ProtoLesson(courseID: 103, period: 2, start: "10:55", end: "12:35", room: "7号館402 または 7号館403")]
        default: return []
        }
    }

    func events(on date: Date) -> [ProtoEvent] {
        if isSameDay(date, today) {
            return [ProtoEvent(id: 1, title: "班の打ち合わせ", start: "21:00", end: "22:30", place: "図書館", tag: "班")]
        }
        if isSameDay(date, day(2)) {
            return [ProtoEvent(id: 2, title: "中間テスト", start: "10:55", end: "12:35", place: "", tag: "中間テスト")]
        }
        if isSameDay(date, day(3)) {
            return [ProtoEvent(id: 3, title: "歯医者", start: nil, end: nil, place: "", tag: "個人")]
        }
        return []
    }

    /// その日が締切の課題（ミュートを除く）
    func due(on date: Date) -> [ProtoTask] {
        tasks
            .filter { t in t.status != .muted && !t.isPastTerm && (t.due.map { isSameDay($0, date) } ?? false) }
            .sorted { $0.due! < $1.due! }
    }

    // MARK: - 表示の文字

    private static func formatter(_ format: String) -> DateFormatter {
        let f = DateFormatter()
        f.locale = Locale(identifier: "ja_JP")
        f.calendar = calendar
        f.timeZone = calendar.timeZone
        f.dateFormat = format
        return f
    }

    private static let timeFormat = formatter("H:mm")
    private static let dateFormat = formatter("M/d(E)")
    private static let monthFormat = formatter("yyyy年M月")
    private static let weekdayFormat = formatter("E")

    func time(_ date: Date?) -> String { date.map { Self.timeFormat.string(from: $0) } ?? "" }
    func date(_ date: Date?) -> String { date.map { Self.dateFormat.string(from: $0) } ?? "締切なし" }
    func month(_ date: Date) -> String { Self.monthFormat.string(from: date) }
    func weekday(_ date: Date) -> String { Self.weekdayFormat.string(from: date) }
    func dayNumber(_ date: Date) -> Int { Self.calendar.component(.day, from: date) }

    /// 「今日」「明日」「12/30(水)」
    func relativeDay(_ date: Date) -> String {
        if isSameDay(date, today) { return "今日" }
        if isSameDay(date, day(1)) { return "明日" }
        if isSameDay(date, day(-1)) { return "昨日" }
        return Self.dateFormat.string(from: date)
    }

    /// 残り時間の「数」と「単位」。大きな数字の表示に使う
    func remaining(_ task: ProtoTask) -> (value: String, unit: String) {
        guard let due = task.due else { return ("−", "締切なし") }
        let left = due.timeIntervalSince(now)
        let abs = Swift.abs(left)
        let suffix = left < 0 ? "超過" : ""
        if abs < 3600 { return ("\(Int(abs / 60))", "分\(suffix)") }
        if abs < 48 * 3600 { return ("\(Int(abs / 3600))", "時間\(suffix)") }
        return ("\(Int(abs / 86400))", "日\(suffix)")
    }

    /// 「あと3時間」「3日超過」「締切なし」
    func remainingText(_ task: ProtoTask) -> String {
        guard let due = task.due else { return "締切なし" }
        let r = remaining(task)
        return due < now ? "\(r.value)\(r.unit)" : "あと\(r.value)\(r.unit)"
    }

    // MARK: - 見本

    private static func seed(now: Date) -> [ProtoTask] {
        let cal = calendar
        func at(_ days: Int, _ h: Int, _ m: Int) -> Date {
            let day = cal.date(byAdding: .day, value: days, to: cal.startOfDay(for: now))!
            return cal.date(bySettingHour: h, minute: m, second: 0, of: day)!
        }
        func task(
            _ n: Int, _ course: Int, _ title: String, _ due: Date?, quiz: Bool = false,
            status: ProtoStatus = .pending, form: Bool = false, past: Bool = false
        ) -> ProtoTask {
            ProtoTask(
                id: "assignment:\(n)", courseID: course, title: title, due: due, status: status, isQuiz: quiz,
                paragraphs: ["教科書の例題 5.2 を参考に、問題 1〜3 を解いて提出してください。"],
                bullets: ["途中の式も書く", "PDF 1つにまとめる"], hasForm: form, isPastTerm: past
            )
        }
        return [
            task(1, 101, "第13回 授業内演習", now.addingTimeInterval(3 * 3600 + 1200)),
            task(2, 102, "第6回 小テスト", at(1, 23, 59), quiz: true),
            task(3, 103, "Unit 9 のふりかえり（授業のあとにフォームから出す）", at(2, 18, 0), form: true),
            task(4, 101, "レポート：トラスの部材力", at(6, 17, 0)),
            task(5, 102, "野帳の提出", nil),
            task(6, 103, "Unit 8 単語テスト", at(-3, 23, 59)),
            task(7, 104, "第7回 演習", at(-40, 23, 59), past: true),
            task(8, 101, "第12回 授業内演習", at(-4, 23, 59), status: .done),
            task(9, 102, "アンケート（任意）", at(4, 12, 0), status: .muted),
        ]
    }
}
#endif
