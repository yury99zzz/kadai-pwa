import Foundation

/// kadai:// URL の行き先。backend/app/bark_push.py の web_url_to_kadai_url が作る形を読む。
public enum DeepLink: Sendable, Equatable {
    case home
    case assignment(id: String)
    case quiz(id: String, shared: Bool)
    case calendar(date: String?)
    case timetable
    case materials
    case courses
    case syllabus
    case notices
    case settings(paired: Bool)
    case admin
    case menu
    case patchNotes(id: String?)

    public static func parse(_ url: URL) -> DeepLink? {
        guard url.scheme == "kadai", let comps = URLComponents(url: url, resolvingAgainstBaseURL: false),
              let root = comps.host?.lowercased() else { return nil }
        var rest = comps.path
        while rest.hasPrefix("/") { rest.removeFirst() }
        let query = Dictionary((comps.queryItems ?? []).map { ($0.name, $0.value ?? "") }, uniquingKeysWith: { a, _ in a })
        switch root {
        case "home": return .home
        case "assignment": return rest.isEmpty ? nil : .assignment(id: rest)
        case "quiz": return rest.isEmpty ? nil : .quiz(id: rest, shared: query["shared"] == "1")
        case "calendar": return .calendar(date: query["d"])
        case "timetable": return .timetable
        case "materials": return .materials
        case "courses": return .courses
        case "syllabus": return .syllabus
        case "notices": return .notices
        case "settings": return .settings(paired: query["paired"] == "1")
        case "admin": return .admin
        case "menu": return .menu
        case "patch-notes": return .patchNotes(id: query["id"])
        default: return nil
        }
    }
}
