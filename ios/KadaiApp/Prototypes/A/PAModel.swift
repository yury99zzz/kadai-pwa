#if DEBUG
import SwiftUI
import UIKit
import Observation

/// 案 A「締切の空」の画面の状態。指の操作と自動再生の両方がここの同じ関数を呼ぶ。

enum PATab: Hashable {
    case tasks, calendar
}

struct PAUndo: Equatable {
    let serial: Int
    let taskID: String
    let previous: ProtoStatus
    let message: String
}

struct PASheetItem: Identifiable {
    let id: String
}

@MainActor
@Observable
final class PAModel {
    let store: ProtoStore
    var tab: PATab = .tasks
    var taskPath: [String] = []
    var calendarPath: [String] = []
    /// 下の「次の締切」の帯から開く詳細
    var sheet: PASheetItem?
    var filter: ProtoFilter = .pending
    /// チェックを付けた直後、行が移る前の少しの間
    var completing: Set<String> = []
    var undo: PAUndo?
    var dayOffset = 0
    /// 日付を進めたか（切り替えの向き）
    var movedForward = true
    var monthExpanded = false
    var successCount = 0
    private var serial = 0

    init(store: ProtoStore, start: ProtoScreen) {
        self.store = store
        switch start {
        case .list:
            break
        case .detail:
            if let next = store.next { taskPath = [next.id] }
        case .calendar:
            tab = .calendar
        }
    }

    private var motion: Animation {
        UIAccessibility.isReduceMotionEnabled ? .easeInOut(duration: 0.2) : .spring(duration: 0.45, bounce: 0.18)
    }

    // MARK: - 移動

    func open(_ id: String) {
        sheet = nil
        if tab == .calendar {
            calendarPath = [id]
        } else {
            taskPath = [id]
        }
    }

    func closeDetail() {
        sheet = nil
        taskPath = []
        calendarPath = []
    }

    func select(filter newValue: ProtoFilter) {
        withAnimation(motion) { filter = newValue }
    }

    func select(day offset: Int) {
        guard offset != dayOffset else { return }
        movedForward = offset > dayOffset
        withAnimation(motion) { dayOffset = offset }
    }

    func setMonth(expanded: Bool) {
        withAnimation(motion) { monthExpanded = expanded }
    }

    // MARK: - 状態の変更

    func toggleDone(_ id: String) {
        guard let task = store.task(id) else { return }
        if completing.contains(id) {
            withAnimation(motion) { _ = completing.remove(id) }
            return
        }
        if task.status == .done {
            apply(.pending, to: id, message: "未提出に戻しました")
            return
        }
        withAnimation(motion) { _ = completing.insert(id) }
        successCount += 1
        Task {
            try? await Task.sleep(for: .milliseconds(650))
            guard completing.contains(id) else { return }
            apply(.done, to: id, message: "提出済みにしました")
            completing.remove(id)
        }
    }

    func toggleMute(_ id: String) {
        guard let task = store.task(id) else { return }
        if task.status == .muted {
            apply(.pending, to: id, message: "ミュートを解除しました")
        } else {
            apply(.muted, to: id, message: "ミュートしました")
        }
    }

    private func apply(_ status: ProtoStatus, to id: String, message: String) {
        guard let task = store.task(id) else { return }
        serial += 1
        let entry = PAUndo(serial: serial, taskID: id, previous: task.status, message: message)
        withAnimation(motion) {
            store.setStatus(status, for: id)
            undo = entry
        }
    }

    func performUndo() {
        guard let entry = undo else { return }
        withAnimation(motion) {
            store.setStatus(entry.previous, for: entry.taskID)
            undo = nil
        }
    }

    // MARK: - 自動再生

    func handle(_ action: ProtoAction) {
        switch action {
        case .showList:
            closeDetail()
            tab = .tasks
        case .showCalendar:
            closeDetail()
            tab = .calendar
        case .openDetail(let id):
            open(id)
        case .closeDetail:
            closeDetail()
        case .toggleDone(let id):
            toggleDone(id)
        case .setFilter(let value):
            select(filter: value)
        case .selectDay(let offset):
            select(day: offset)
        case .scroll:
            break
        }
    }
}
#endif
