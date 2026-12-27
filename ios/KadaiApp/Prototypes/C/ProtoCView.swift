#if DEBUG
import SwiftUI

/// 案C「雫（しずく）」：操作はすべて下に浮かぶガラスの雫で、融けて・分かれて・形を変える。

enum PCTab: Hashable {
    case list, calendar
}

struct PCUndo: Equatable {
    let serial: Int
    let id: String
    let previous: ProtoStatus
    let message: String
}

struct ProtoCView: View {
    let store: ProtoStore
    let start: ProtoScreen

    @State private var tab: PCTab
    @State private var path: [String]
    @State private var filter: ProtoFilter = .pending
    @State private var filterOpen = false
    @State private var undo: PCUndo?
    @State private var serial = 0
    @State private var doneCount = 0
    @State private var dayOffset = 0
    @State private var monthMode = false
    @State private var listPosition = ScrollPosition(edge: .top)
    @State private var calendarPosition = ScrollPosition(edge: .top)
    @Namespace private var zoom
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(store: ProtoStore, start: ProtoScreen) {
        self.store = store
        self.start = start
        var first: [String] = []
        if start == .detail, let next = store.next { first = [next.id] }
        _tab = State(initialValue: start == .calendar ? .calendar : .list)
        _path = State(initialValue: first)
    }

    private var motion: Animation {
        reduceMotion ? .easeInOut(duration: 0.2) : .spring(duration: 0.5, bounce: 0.28)
    }

    var body: some View {
        NavigationStack(path: $path) {
            root
                .toolbar(.hidden, for: .navigationBar)
                .navigationDestination(for: String.self) { id in
                    detail(id)
                }
        }
        .sensoryFeedback(.success, trigger: doneCount)
        .sensoryFeedback(.selection, trigger: filter)
        .sensoryFeedback(.selection, trigger: dayOffset)
        .onChange(of: store.command) { _, command in
            if let command { run(command.action) }
        }
    }

    private var root: some View {
        ZStack {
            screen
        }
        .overlay(alignment: .bottom) {
            PCDock(
                store: store,
                tab: tab,
                filter: filter,
                filterOpen: filterOpen,
                undo: undo,
                onTab: switchTab,
                onToggleFilter: toggleFilterMenu,
                onFilter: choose,
                onUndo: applyUndo
            )
        }
        .task(id: undo?.serial) {
            guard undo != nil else { return }
            try? await Task.sleep(for: .seconds(4))
            if Task.isCancelled { return }
            withAnimation(motion) { undo = nil }
        }
    }

    @ViewBuilder
    private var screen: some View {
        if tab == .list {
            PCListScreen(
                store: store,
                filter: filter,
                zoom: zoom,
                position: $listPosition,
                onOpen: open,
                onToggle: toggleDone,
                onMute: toggleMute
            )
            .transition(.opacity)
        } else {
            PCCalendarScreen(
                store: store,
                dayOffset: dayOffset,
                monthMode: monthMode,
                zoom: zoom,
                position: $calendarPosition,
                onSelect: select,
                onMonth: toggleMonth,
                onOpen: open
            )
            .transition(.opacity)
        }
    }

    private func detail(_ id: String) -> some View {
        PCDetailScreen(store: store, id: id, onToggle: toggleDone, onMute: toggleMute)
            .navigationTransition(.zoom(sourceID: id, in: zoom))
    }

    // MARK: - 操作（指でも自動再生でも同じ道を通る）

    private func open(_ id: String) {
        filterOpen = false
        path = [id]
    }

    private func switchTab(_ next: PCTab) {
        withAnimation(motion) {
            tab = next
            filterOpen = false
        }
    }

    private func toggleFilterMenu() {
        withAnimation(motion) { filterOpen.toggle() }
    }

    private func choose(_ next: ProtoFilter) {
        withAnimation(motion) {
            filter = next
            filterOpen = false
            listPosition.scrollTo(edge: .top)
        }
    }

    private func toggleDone(_ id: String) {
        guard let task = store.task(id) else { return }
        let previous = task.status
        let finishing = previous != .done
        let message = finishing ? "提出済みにしました" : "未提出に戻しました"
        record(id: id, previous: previous, message: message)
        if finishing { doneCount += 1 }
        withAnimation(motion) { store.toggleDone(id) }
    }

    private func toggleMute(_ id: String) {
        guard let task = store.task(id) else { return }
        let previous = task.status
        let message = previous == .muted ? "ミュートを解除しました" : "ミュートしました"
        record(id: id, previous: previous, message: message)
        withAnimation(motion) { store.toggleMute(id) }
    }

    private func record(id: String, previous: ProtoStatus, message: String) {
        serial += 1
        let next = PCUndo(serial: serial, id: id, previous: previous, message: message)
        withAnimation(motion) {
            filterOpen = false
            undo = next
        }
    }

    private func applyUndo() {
        guard let target = undo else { return }
        withAnimation(motion) {
            store.setStatus(target.previous, for: target.id)
            undo = nil
        }
    }

    private func select(_ offset: Int) {
        guard offset != dayOffset else { return }
        withAnimation(motion) { dayOffset = offset }
    }

    private func toggleMonth() {
        withAnimation(motion) { monthMode.toggle() }
    }

    // MARK: - 自動再生

    private func run(_ action: ProtoAction) {
        switch action {
        case .showList:
            path = []
            switchTab(.list)
        case .showCalendar:
            path = []
            switchTab(.calendar)
        case .openDetail(let id):
            open(id)
        case .closeDetail:
            path = []
        case .toggleDone(let id):
            toggleDone(id)
        case .setFilter(let next):
            playFilter(next)
        case .selectDay(let offset):
            select(offset)
        case .scroll(let toBottom):
            scroll(toBottom)
        }
    }

    /// 雫を分けてから選ぶ（指の操作と同じ 2 段）
    private func playFilter(_ next: ProtoFilter) {
        withAnimation(motion) {
            undo = nil
            filterOpen = true
        }
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(0.6))
            choose(next)
        }
    }

    private func scroll(_ toBottom: Bool) {
        guard path.isEmpty else { return }
        let edge: Edge = toBottom ? .bottom : .top
        withAnimation(.smooth(duration: 1.0)) {
            if tab == .list {
                listPosition.scrollTo(edge: edge)
            } else {
                calendarPosition.scrollTo(edge: edge)
            }
        }
    }
}
#endif
