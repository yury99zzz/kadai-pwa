import Foundation

/// 下のタブ（端末に覚えるので、値は名前の文字列）
public enum AppTab: String, Hashable, Sendable {
    case assignments, calendar, materials, menu
}

/// タブの中の行き先。開く画面が受け取って消す
public enum RouteTarget: Equatable, Sendable {
    case assignment(String)
    case calendarToday
    case calendarDay(String)
    case timetable
    case syllabus
    case notifySettings
    case notices
    case patchNotes(String?)
    case admin
}

/// kadai:// の行き先を、どのタブのどこへ振り分けるか
public struct RoutePlan: Equatable, Sendable {
    public var tab: AppTab
    public var target: RouteTarget?

    public init(tab: AppTab, target: RouteTarget? = nil) {
        self.tab = tab
        self.target = target
    }

    /// `isAdmin` は、まだ自分の情報が無ければ nil
    public init(_ link: DeepLink, isAdmin: Bool?) {
        switch link {
        case .home:
            self.init(tab: .assignments)
        case .assignment(let id), .quiz(let id, _):
            self.init(tab: .assignments, target: .assignment(id))
        case .calendar(let date):
            self.init(tab: .calendar, target: date.map(RouteTarget.calendarDay) ?? .calendarToday)
        case .timetable:
            self.init(tab: .calendar, target: .timetable)
        case .materials, .courses:
            // 受講コースは自動で決まる（前の版のコース選択へのリンクは授業タブへ）
            self.init(tab: .materials)
        case .syllabus:
            self.init(tab: .materials, target: .syllabus)
        case .settings:
            self.init(tab: .menu, target: .notifySettings)
        case .notices:
            self.init(tab: .menu, target: .notices)
        case .patchNotes(let id):
            self.init(tab: .menu, target: .patchNotes(id))
        case .admin:
            // 起動直後は自分の情報がまだ無いので、運用者でないと分かっている時だけ止める（サーバー側でも確かめる）
            self.init(tab: .menu, target: isAdmin != false ? .admin : nil)
        case .menu:
            self.init(tab: .menu)
        }
    }
}
