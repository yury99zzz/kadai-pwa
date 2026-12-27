#if DEBUG
import SwiftUI
import Observation

struct PESpan {
    let start: Date
    let end: Date
    var seconds: TimeInterval { end.timeIntervalSince(start) }
}

/// 路線の上の 1 駅
struct PEStop: Identifiable {
    enum Kind {
        case now
        case gap(TimeInterval)
        case lesson(ProtoLesson)
        case event(ProtoEvent)
        case deadline(ProtoTask)
    }

    let id: String
    let time: Date?
    let end: Date?
    let kind: Kind
}

struct PEToast: Equatable {
    let serial: Int
    let taskID: String
    let previous: ProtoStatus
    let message: String
}

struct PEScrollRequest: Equatable {
    let serial: Int
    let target: String
}

@MainActor
@Observable
final class PEModel {
    let store: ProtoStore
    var filter: ProtoFilter = .pending
    /// 選んでいる日（今日から何日後か）
    var selected = 0
    var calendarOpen = false
    var openID: String?
    var openKey: String?
    /// 「済」の判子を押している途中の課題
    var stamping: Set<String> = []
    var toast: PEToast?
    var routeScroll: PEScrollRequest?
    var detailScroll: PEScrollRequest?
    var calendarScroll: PEScrollRequest?
    var reduceMotion = false
    var doneCount = 0
    private var serial = 0

    /// 路線に出す日数
    let span = 14

    init(store: ProtoStore, start: ProtoScreen) {
        self.store = store
        if start == .calendar { calendarOpen = true }
        if start == .detail, let next = store.next {
            openID = next.id
            openKey = "route-" + next.id
        }
    }

    var motion: Animation {
        reduceMotion ? .easeInOut(duration: 0.2) : .spring(duration: 0.48, bounce: 0.16)
    }

    private func nextSerial() -> Int {
        serial += 1
        return serial
    }

    // MARK: - 操作

    func open(_ id: String, key: String) {
        withAnimation(motion) {
            openID = id
            openKey = key
        }
    }

    func close() {
        withAnimation(motion) {
            openID = nil
            openKey = nil
        }
    }

    func setFilter(_ value: ProtoFilter) {
        withAnimation(motion) { filter = value }
        routeScroll = PEScrollRequest(serial: nextSerial(), target: "top")
    }

    func setCalendar(_ open: Bool) {
        withAnimation(motion) { calendarOpen = open }
    }

    func select(_ offset: Int) {
        withAnimation(motion) { selected = offset }
        if calendarOpen { return }
        if filter != .pending { withAnimation(motion) { filter = .pending } }
        let clamped = min(max(offset, 0), span - 1)
        let target = clamped == 0 ? "top" : "day-\(clamped)"
        routeScroll = PEScrollRequest(serial: nextSerial(), target: target)
    }

    func toggleDone(_ id: String) {
        guard let task = store.task(id) else { return }
        change(id, to: task.status == .done ? .pending : .done)
    }

    func toggleMute(_ id: String) {
        guard let task = store.task(id) else { return }
        change(id, to: task.status == .muted ? .pending : .muted)
    }

    func change(_ id: String, to status: ProtoStatus) {
        guard let task = store.task(id), !stamping.contains(id) else { return }
        let previous = task.status
        let message: String
        switch status {
        case .done: message = "提出済みにしました"
        case .muted: message = "ミュートしました"
        case .pending: message = "未提出に戻しました"
        }
        let newToast = PEToast(serial: nextSerial(), taskID: id, previous: previous, message: message)
        if status == .done { doneCount += 1 }
        if status == .done && !reduceMotion {
            withAnimation(motion) { _ = stamping.insert(id) }
            Task { @MainActor in
                try? await Task.sleep(for: .seconds(0.8))
                withAnimation(motion) {
                    store.setStatus(status, for: id)
                    stamping.remove(id)
                    toast = newToast
                }
            }
        } else {
            withAnimation(motion) {
                store.setStatus(status, for: id)
                toast = newToast
            }
        }
    }

    func undo() {
        guard let t = toast else { return }
        withAnimation(motion) {
            store.setStatus(t.previous, for: t.taskID)
            toast = nil
        }
    }

    func handle(_ action: ProtoAction) {
        switch action {
        case .showList:
            close()
            setCalendar(false)
        case .showCalendar:
            close()
            setCalendar(true)
        case .openDetail(let id):
            let prefix = calendarOpen ? "cal-" : "route-"
            open(id, key: prefix + id)
        case .closeDetail:
            close()
        case .toggleDone(let id):
            toggleDone(id)
        case .setFilter(let value):
            setFilter(value)
        case .selectDay(let offset):
            select(offset)
        case .scroll(let toBottom):
            let request = PEScrollRequest(serial: nextSerial(), target: toBottom ? "bottom" : "top")
            if openID != nil {
                detailScroll = request
            } else if calendarOpen {
                calendarScroll = request
            } else {
                routeScroll = request
            }
        }
    }

    // MARK: - 時間の計算

    func dayIndex(_ date: Date) -> Int {
        let start = ProtoStore.calendar.startOfDay(for: date)
        return ProtoStore.calendar.dateComponents([.day], from: store.today, to: start).day ?? 0
    }

    func clock(_ text: String?, day: Int) -> Date? {
        guard let text else { return nil }
        let parts = text.split(separator: ":")
        guard parts.count == 2, let h = Int(parts[0]), let m = Int(parts[1]) else { return nil }
        return store.day(day).addingTimeInterval(TimeInterval(h * 3600 + m * 60))
    }

    func busy(day: Int) -> [PESpan] {
        var result: [PESpan] = []
        let date = store.day(day)
        for lesson in store.lessons(on: date) where !lesson.cancelled {
            if let s = clock(lesson.start, day: day), let e = clock(lesson.end, day: day) {
                result.append(PESpan(start: s, end: e))
            }
        }
        for event in store.events(on: date) {
            if let s = clock(event.start, day: day), let e = clock(event.end, day: day) {
                result.append(PESpan(start: s, end: e))
            }
        }
        return result.sorted { $0.start < $1.start }
    }

    /// その日の 7〜24 時のうち、授業も予定もない時間（`from`〜`to` に限る）
    func freeSpans(day: Int, from: Date, to: Date) -> [PESpan] {
        let base = store.day(day)
        let low = max(from, base.addingTimeInterval(7 * 3600))
        let high = min(to, base.addingTimeInterval(24 * 3600))
        if low >= high { return [] }
        var result: [PESpan] = []
        var cursor = low
        for block in busy(day: day) {
            if block.end <= cursor { continue }
            if block.start >= high { break }
            if block.start > cursor { result.append(PESpan(start: cursor, end: block.start)) }
            cursor = max(cursor, block.end)
        }
        if cursor < high { result.append(PESpan(start: cursor, end: high)) }
        return result
    }

    func freeSeconds(day: Int, until: Date) -> TimeInterval {
        freeSpans(day: day, from: store.now, to: until).reduce(0) { $0 + $1.seconds }
    }

    /// いまから締切までに手が空く時間の合計
    func freeSeconds(until due: Date) -> TimeInterval {
        let last = min(max(dayIndex(due), 0), 30)
        var total: TimeInterval = 0
        for day in 0...last { total += freeSeconds(day: day, until: due) }
        return total
    }

    func durationText(_ seconds: TimeInterval) -> String {
        let minutes = Int(seconds / 60)
        let h = minutes / 60
        let m = minutes % 60
        if h == 0 { return "\(m)分" }
        if h >= 24 || m == 0 { return "\(h)時間" }
        return "\(h)時間\(m)分"
    }

    // MARK: - 路線の組み立て

    var overdueEarlier: [ProtoTask] {
        store.tasks(.pending).filter { ($0.due ?? .distantFuture) < store.today }
    }

    var undated: [ProtoTask] {
        store.tasks(filter).filter { $0.due == nil }
    }

    func stops(day: Int, includeDone: Bool) -> [PEStop] {
        let date = store.day(day)
        var items: [PEStop] = []
        for lesson in store.lessons(on: date) {
            items.append(PEStop(id: "l-\(day)-\(lesson.id)", time: clock(lesson.start, day: day), end: clock(lesson.end, day: day), kind: .lesson(lesson)))
        }
        for event in store.events(on: date) {
            items.append(PEStop(id: "e-\(event.id)", time: clock(event.start, day: day), end: clock(event.end, day: day), kind: .event(event)))
        }
        for task in store.due(on: date) where includeDone || task.status == .pending {
            items.append(PEStop(id: task.id, time: task.due, end: task.due, kind: .deadline(task)))
        }
        if day == 0 {
            items.append(PEStop(id: "now", time: store.now, end: store.now, kind: .now))
        }
        items.sort { ($0.time ?? date) < ($1.time ?? date) }
        return withGaps(items, day: day)
    }

    private func withGaps(_ items: [PEStop], day: Int) -> [PEStop] {
        var result: [PEStop] = []
        var cursor: Date?
        for item in items {
            if let c = cursor, let t = item.time, t.timeIntervalSince(c) >= 1800, c >= store.now {
                result.append(PEStop(id: "g-\(day)-\(item.id)", time: nil, end: nil, kind: .gap(t.timeIntervalSince(c))))
            }
            result.append(item)
            if let e = item.end {
                cursor = max(cursor ?? e, e)
            }
        }
        return result
    }
}
#endif
