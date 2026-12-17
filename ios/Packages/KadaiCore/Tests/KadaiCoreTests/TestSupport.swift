import Foundation
@testable import KadaiCore

/// 日本時間の日時から Date を作る。
func jst(_ y: Int, _ m: Int, _ d: Int, _ h: Int = 0, _ min: Int = 0) -> Date {
    var c = DateComponents()
    c.year = y; c.month = m; c.day = d; c.hour = h; c.minute = min; c.second = 0
    return KadaiDate.jst.date(from: c)!
}

func assignment(
    _ id: String, due: Date? = nil, unlock: Date? = nil, status: AssignmentStatus = .pending, title: String? = nil
) -> LocalAssignment {
    LocalAssignment(id: id, courseId: 1, courseName: "構造力学", title: title ?? "課題\(id)", dueAt: due, unlockAt: unlock, status: status)
}
