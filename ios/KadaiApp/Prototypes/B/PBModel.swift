#if DEBUG
import SwiftUI
import Observation

enum PBTab: Hashable {
    case list, calendar
}

struct PBRoute: Hashable {
    let taskID: String
    /// 画面が広がる起点（一覧の行か、暦の行か）
    let source: String
}

struct PBUndo: Equatable {
    let serial: Int
    let taskID: String
    let previous: ProtoStatus
    let message: String
}

/// 案Bの画面の状態。データそのものは ProtoStore が持つ
@MainActor
@Observable
final class PBModel {
    var tab: PBTab
    var path: [PBRoute]
    var filter: ProtoFilter = .pending
    var expandedID: String?
    var completing: Set<String> = []
    var undo: PBUndo?
    var dayOffset = 0
    var dayDirection = 1
    var monthOpen = false
    var finding = false
    var reduceMotion = false
    /// 触覚の合図
    var doneTick = 0
    var softTick = 0

    private var undoSerial = 0

    init(tab: PBTab, path: [PBRoute]) {
        self.tab = tab
        self.path = path
    }

    var spring: Animation {
        reduceMotion ? .easeInOut(duration: 0.2) : .spring(duration: 0.42, bounce: 0.18)
    }

    func select(tab next: PBTab) {
        withAnimation(spring) {
            path = []
            tab = next
            finding = false
        }
        softTick += 1
    }

    func select(filter next: ProtoFilter) {
        withAnimation(spring) {
            expandedID = nil
            filter = next
        }
        softTick += 1
    }

    func select(day offset: Int) {
        guard offset != dayOffset else { return }
        dayDirection = offset > dayOffset ? 1 : -1
        withAnimation(spring) { dayOffset = offset }
        softTick += 1
    }

    func expand(_ id: String) {
        withAnimation(spring) {
            expandedID = expandedID == id ? nil : id
        }
        softTick += 1
    }

    func open(_ id: String, source: String) {
        path = [PBRoute(taskID: id, source: source)]
    }

    /// 自動再生：行がカードに開いてから、ページに広がる
    func openFromList(_ id: String) {
        withAnimation(spring) {
            tab = .list
            filter = .pending
            expandedID = id
        }
        Task {
            try? await Task.sleep(for: .milliseconds(700))
            open(id, source: "list-\(id)")
        }
    }

    /// チェックを描き切ってから、行を移す
    func toggleDone(_ id: String, store: ProtoStore) {
        guard let task = store.task(id), !completing.contains(id) else { return }
        if task.status == .done {
            change(id, to: .pending, message: "未提出に戻しました", store: store)
            return
        }
        withAnimation(.easeOut(duration: 0.36)) { _ = completing.insert(id) }
        doneTick += 1
        Task {
            try? await Task.sleep(for: .milliseconds(700))
            change(id, to: .done, message: "提出済みにしました", store: store)
        }
    }

    func toggleMute(_ id: String, store: ProtoStore) {
        guard let task = store.task(id) else { return }
        if task.status == .muted {
            change(id, to: .pending, message: "ミュートを解除しました", store: store)
        } else {
            change(id, to: .muted, message: "ミュートしました", store: store)
        }
        softTick += 1
    }

    private func change(_ id: String, to status: ProtoStatus, message: String, store: ProtoStore) {
        guard let task = store.task(id) else { return }
        undoSerial += 1
        let entry = PBUndo(serial: undoSerial, taskID: id, previous: task.status, message: message)
        withAnimation(spring) {
            completing.remove(id)
            store.setStatus(status, for: id)
            if path.isEmpty && expandedID == id { expandedID = nil }
            undo = entry
        }
    }

    func revert(store: ProtoStore) {
        guard let entry = undo else { return }
        withAnimation(spring) {
            store.setStatus(entry.previous, for: entry.taskID)
            undo = nil
        }
        softTick += 1
    }
}

/// 一覧の日付ごとのまとまり。左の欄に大きな日付を置く
struct PBGroup: Identifiable {
    let id: String
    let big: String
    let small: String
    let hot: Bool
    var items: [ProtoTask]
}

extension ProtoStore {
    func pbGroups(_ filter: ProtoFilter) -> [PBGroup] {
        var groups: [PBGroup] = []
        for task in tasks(filter) {
            let group = pbGroup(for: task, filter: filter)
            if let index = groups.firstIndex(where: { $0.id == group.id }) {
                groups[index].items.append(task)
            } else {
                groups.append(group)
            }
        }
        return groups
    }

    private func pbGroup(for task: ProtoTask, filter: ProtoFilter) -> PBGroup {
        guard let due = task.due else {
            return PBGroup(id: "none", big: "—", small: "締切なし", hot: false, items: [task])
        }
        if filter == .pending && due < now {
            return PBGroup(id: "overdue", big: "!", small: "超過", hot: true, items: [task])
        }
        let month = Self.calendar.component(.month, from: due)
        var small = "\(month)月 \(weekday(due))"
        if isSameDay(due, today) { small = "今日" }
        if isSameDay(due, day(1)) { small = "明日" }
        let key = "\(month)-\(dayNumber(due))"
        return PBGroup(id: key, big: "\(dayNumber(due))", small: small, hot: isSameDay(due, today), items: [task])
    }

    func pbGlyph(_ task: ProtoTask, completing: Bool) -> PBGlyphKind {
        if completing || task.status == .done { return .done }
        if task.status == .muted { return .muted }
        switch urgency(task) {
        case .overdue: return .overdue
        case .soon: return .urgent
        case .none: return .undated
        case .near, .normal: return .open
        }
    }

    /// 扇形は少しだけでも見えるように下限を置く
    func pbPie(_ task: ProtoTask) -> Double { max(0.08, pressure(task)) }

    func pbOffset(of date: Date) -> Int {
        Self.calendar.dateComponents([.day], from: today, to: date).day ?? 0
    }

    func pbMonth(_ date: Date) -> Int { Self.calendar.component(.month, from: date) }
}
#endif
