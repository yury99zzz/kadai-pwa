import Foundation

public struct GroupedCourseSlot: Sendable, Equatable {
    public var slots: [String]
    public var rooms: String
    public var certain: Bool

    public init(slots: [String], rooms: String, certain: Bool) {
        self.slots = slots
        self.rooms = rooms
        self.certain = certain
    }
}

public enum SyllabusHelper {
    /// backend/app/crawler/syllabus.py と同じく、`slot_keys`（例: `"|2火1||2金2|"`）を作る。
    public static func computeSlotKeys(slotsText: String) -> String {
        let normalized = slotsText.precomposedStringWithCompatibilityMapping
        var keys: [String] = []
        var seen: Set<String> = []

        let quarterPattern = #"第(\d)クォーター\s*([月火水木金土日])曜日\s*(\d)時限"#
        if let regex = try? NSRegularExpression(pattern: quarterPattern) {
            let nsRange = NSRange(normalized.startIndex..<normalized.endIndex, in: normalized)
            for match in regex.matches(in: normalized, range: nsRange) {
                guard match.numberOfRanges == 4,
                      let r1 = Range(match.range(at: 1), in: normalized),
                      let r2 = Range(match.range(at: 2), in: normalized),
                      let r3 = Range(match.range(at: 3), in: normalized) else { continue }
                let token = "|\(normalized[r1])\(normalized[r2])\(normalized[r3])|"
                if seen.insert(token).inserted {
                    keys.append(token)
                }
            }
        }

        if keys.isEmpty {
            let halfPattern = #"(前学期|後学期|前期|後期|通年)[^月火水木金土日]*([月火水木金土日])曜日\s*(\d)時限"#
            if let regex = try? NSRegularExpression(pattern: halfPattern) {
                let nsRange = NSRange(normalized.startIndex..<normalized.endIndex, in: normalized)
                for match in regex.matches(in: normalized, range: nsRange) {
                    guard match.numberOfRanges == 4,
                          let r2 = Range(match.range(at: 2), in: normalized),
                          let r3 = Range(match.range(at: 3), in: normalized) else { continue }
                    let token = "|0\(normalized[r2])\(normalized[r3])|"
                    if seen.insert(token).inserted {
                        keys.append(token)
                    }
                }
            }
        }

        return keys.joined()
    }

    /// 「第２クォーター 火曜日 １時限 / 第２クォーター 金曜日 ２時限」→「2Q 火1・金2」。
    public static func compactSlots(slotsText: String, termText: String) -> String {
        let normalized = slotsText.precomposedStringWithCompatibilityMapping
        var order: [String] = []
        var byQ: [String: [String]] = [:]

        let quarterPattern = #"第(\d)クォーター\s*([月火水木金土日])曜日\s*(\d)時限"#
        if let regex = try? NSRegularExpression(pattern: quarterPattern) {
            let nsRange = NSRange(normalized.startIndex..<normalized.endIndex, in: normalized)
            for match in regex.matches(in: normalized, range: nsRange) {
                guard match.numberOfRanges == 4,
                      let r1 = Range(match.range(at: 1), in: normalized),
                      let r2 = Range(match.range(at: 2), in: normalized),
                      let r3 = Range(match.range(at: 3), in: normalized) else { continue }
                let q = String(normalized[r1])
                let slot = "\(normalized[r2])\(normalized[r3])"
                if byQ[q] == nil {
                    order.append(q)
                    byQ[q] = []
                }
                if !byQ[q]!.contains(slot) {
                    byQ[q]!.append(slot)
                }
            }
        }

        if !order.isEmpty {
            return order.map { q in "\(q)Q \(byQ[q]!.joined(separator: "・"))" }.joined(separator: " ／ ")
        }

        let halfPattern = #"(前学期|後学期|前期|後期|通年)[^月火水木金土日]*([月火水木金土日])曜日\s*(\d)時限"#
        if let regex = try? NSRegularExpression(pattern: halfPattern) {
            let nsRange = NSRange(normalized.startIndex..<normalized.endIndex, in: normalized)
            if let match = regex.firstMatch(in: normalized, range: nsRange),
               match.numberOfRanges == 4,
               let r1 = Range(match.range(at: 1), in: normalized),
               let r2 = Range(match.range(at: 2), in: normalized),
               let r3 = Range(match.range(at: 3), in: normalized) {
                return "\(normalized[r1]) \(normalized[r2])\(normalized[r3])"
            }
        }

        return slotsText.isEmpty ? termText : slotsText
    }

    /// 「生産工学部 土木工学科」→「土木工学科」。
    public static func shortDept(_ dept: String) -> String {
        dept.replacingOccurrences(of: #"^生産工学部\s*"#, with: "", options: .regularExpression)
    }

    /// 週のはじめの授業から並べるための番号（月1→1、火3→23）。時限が分からないコースは最後（999）。
    public static func slotOrder(_ slots: [CourseTimetableSlot]) -> Int {
        let days = Array("月火水木金土日")
        return slots.compactMap { s -> Int? in
            guard let first = s.slot.first, let day = days.firstIndex(of: first) else { return nil }
            return day * 20 + (Int(s.slot.dropFirst().prefix(while: { $0.isNumber })) ?? 0)
        }.min() ?? 999
    }

    /// 同じ教室のコマを「月3・月4・木3：39号館302」の形でまとめる。
    public static func groupTimetableSlots(_ slots: [CourseTimetableSlot]) -> [GroupedCourseSlot] {
        var order: [String] = []
        var grouped: [String: GroupedCourseSlot] = [:]
        for s in slots {
            let key = "\(s.rooms)|\(s.certain)"
            if grouped[key] == nil {
                order.append(key)
                grouped[key] = GroupedCourseSlot(slots: [], rooms: s.rooms, certain: s.certain)
            }
            if !grouped[key]!.slots.contains(s.slot) {
                grouped[key]!.slots.append(s.slot)
            }
        }
        return order.compactMap { grouped[$0] }
    }
}
