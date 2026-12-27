#if DEBUG
import SwiftUI

/// 案 D「指先」の入口。すべてが指に付いて動き、途中で掴み直せる。
struct ProtoDView: View {
    let store: ProtoStore
    let start: ProtoScreen
    @State private var model = PDModel()
    @State private var prepared = false
    @Namespace private var space
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(store: ProtoStore, start: ProtoScreen) {
        self.store = store
        self.start = start
    }

    var body: some View {
        GeometryReader { geo in
            ZStack {
                PDTheme.background.ignoresSafeArea()
                pages(width: geo.size.width)
                    .accessibilityHidden(model.openID != nil)
                bottomBar
                    .accessibilityHidden(model.openID != nil)
                PDDetailLayer(store: store, model: model, space: space, insets: geo.safeAreaInsets)
                    .ignoresSafeArea()
                PDBurst(trigger: model.burst)
            }
        }
        .tint(PDTheme.accent)
        .sensoryFeedback(.success, trigger: model.burst)
        .sensoryFeedback(.impact(weight: .medium), trigger: model.armTick)
        .sensoryFeedback(.selection, trigger: model.filter)
        .sensoryFeedback(.selection, trigger: model.day)
        .onAppear(perform: prepare)
        .onChange(of: store.command) { _, command in
            if let command { run(command.action) }
        }
    }

    private func pages(width: CGFloat) -> some View {
        HStack(spacing: 0) {
            PDListView(store: store, model: model, space: space)
                .frame(width: width)
                .accessibilityHidden(model.onCalendar)
            PDCalendarView(store: store, model: model, space: space)
                .frame(width: width)
                .accessibilityHidden(!model.onCalendar)
        }
        .offset(x: -model.page * width)
        .frame(width: width, alignment: .leading)
    }

    private var bottomBar: some View {
        VStack(spacing: 10) {
            Spacer()
            if let undo = model.undo {
                PDUndoBar(store: store, model: model, undo: undo)
                    .id(undo.serial)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            PDDock(model: model)
        }
        .padding(.horizontal, 16)
        .padding(.bottom, 8)
    }

    private func prepare() {
        if prepared { return }
        prepared = true
        if start == .calendar { model.page = 1 }
        if start == .detail, let next = store.next {
            model.openID = next.id
            model.expanded = true
        }
    }

    // MARK: - 自動再生

    private func run(_ action: ProtoAction) {
        switch action {
        case .showList:
            model.goPage(0)
        case .showCalendar:
            model.goPage(1)
            previewMonth()
        case .openDetail(let id):
            open(id)
        case .closeDetail:
            PDDetailLayer.close(model: model, reduceMotion: reduceMotion)
        case .toggleDone(let id):
            toggle(id)
        case .setFilter(let filter):
            model.setFilter(filter)
        case .selectDay(let offset):
            model.selectDay(offset)
        case .scroll(let toBottom):
            model.scrollToBottom = toBottom
            model.scrollTick += 1
        }
    }

    private func open(_ id: String) {
        guard let task = store.task(id) else { return }
        model.goPage(0)
        model.setFilter(ProtoFilter(rawValue: task.status.rawValue) ?? .pending)
        model.origin = "list"
        model.openSerial += 1
        model.openID = id
    }

    private func toggle(_ id: String) {
        guard let task = store.task(id) else { return }
        let visible = !model.onCalendar && model.openID == nil && task.status.rawValue == model.filter.rawValue
        if visible {
            model.autoSwipe = id
        } else {
            model.apply(task.status == .done ? .pending : .done, to: id, store: store)
        }
    }

    /// 撮影用：週から月へ伸ばして戻す
    private func previewMonth() {
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(600))
            model.setMonth(1)
            try? await Task.sleep(for: .milliseconds(900))
            model.setMonth(0)
        }
    }
}

/// 下の切り替え。つまんで横へ引くと、画面が指に付いて動く
struct PDDock: View {
    let model: PDModel
    @State private var base: CGFloat?
    @ScaledMetric(relativeTo: .subheadline) private var segment: CGFloat = 132

    private var width: CGFloat { min(segment, 165) }

    var body: some View {
        HStack(spacing: 0) {
            item("課題", symbol: "square.stack.fill", target: 0)
            item("カレンダー", symbol: "calendar", target: 1)
        }
        .background(alignment: .leading) { indicator }
        .padding(5)
        .glassEffect(.regular.interactive(), in: Capsule())
        .highPriorityGesture(drag)
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
    }

    private var indicator: some View {
        Capsule()
            .fill(PDTheme.accent)
            .frame(width: width)
            .offset(x: model.page * width)
    }

    private func item(_ title: String, symbol: String, target: CGFloat) -> some View {
        let selected = abs(model.page - target) < 0.5
        return Button {
            model.goPage(target)
        } label: {
            Label(title, systemImage: symbol)
                .font(.subheadline.weight(.bold))
                .lineLimit(1)
                .minimumScaleFactor(0.8)
                .foregroundStyle(selected ? PDTheme.onAccent : Color.primary)
                .frame(width: width)
                .frame(minHeight: 48)
                .contentShape(Capsule())
        }
        .buttonStyle(PDPressStyle(depth: 0.9))
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private var drag: some Gesture {
        DragGesture(minimumDistance: 8)
            .onChanged { value in
                let from = base ?? model.page
                base = from
                var next = from + value.translation.width / width
                if next < 0 { next = pdRubber(next, limit: 0.25) }
                if next > 1 { next = 1 + pdRubber(next - 1, limit: 0.25) }
                withAnimation(.interactiveSpring) { model.page = next }
            }
            .onEnded { value in
                base = nil
                let speed = value.velocity.width / width
                let predicted = model.page + speed * 0.15
                model.goPage(predicted > 0.5 ? 1 : 0, velocity: speed)
            }
    }
}

/// 取り消しの帯。下へ払うと閉じる
struct PDUndoBar: View {
    let store: ProtoStore
    let model: PDModel
    let undo: PDModel.Undo
    @State private var remaining: CGFloat = 1
    @State private var dragY: CGFloat = 0

    var body: some View {
        HStack(spacing: 12) {
            texts
            Spacer(minLength: 8)
            revertButton
        }
        .padding(.leading, 18)
        .padding(.trailing, 8)
        .padding(.vertical, 8)
        .background(PDTheme.card, in: RoundedRectangle(cornerRadius: 22))
        .overlay(alignment: .bottom) { timer }
        .shadow(color: .black.opacity(0.18), radius: 14, y: 6)
        .offset(y: dragY)
        .gesture(dismissDrag)
        .task { await countDown() }
    }

    private var texts: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(undo.message).font(.subheadline.weight(.bold))
            Text(store.task(undo.id)?.title ?? "")
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
        }
        .accessibilityElement(children: .combine)
    }

    private var revertButton: some View {
        Button {
            model.revert(store: store)
        } label: {
            Label("元に戻す", systemImage: "arrow.uturn.backward")
                .font(.subheadline.weight(.bold))
                .padding(.horizontal, 14)
                .frame(minHeight: 44)
                .background(PDTheme.accent.opacity(0.14), in: Capsule())
        }
        .buttonStyle(PDPressStyle())
    }

    private var timer: some View {
        Capsule()
            .fill(PDTheme.accent)
            .frame(height: 3)
            .scaleEffect(x: remaining, anchor: .leading)
            .padding(.horizontal, 22)
    }

    private var dismissDrag: some Gesture {
        DragGesture()
            .onChanged { value in
                let y = value.translation.height
                dragY = y < 0 ? pdRubber(y, limit: 30) : y
            }
            .onEnded { value in
                if value.predictedEndTranslation.height > 60 {
                    withAnimation(.spring(duration: 0.3, bounce: 0)) { model.undo = nil }
                } else {
                    withAnimation(.spring(duration: 0.35, bounce: 0.35)) { dragY = 0 }
                }
            }
    }

    private func countDown() async {
        withAnimation(.linear(duration: 6)) { remaining = 0 }
        try? await Task.sleep(for: .seconds(6))
        if Task.isCancelled { return }
        if model.undo?.serial == undo.serial {
            withAnimation(.spring(duration: 0.35, bounce: 0)) { model.undo = nil }
        }
    }
}
#endif
