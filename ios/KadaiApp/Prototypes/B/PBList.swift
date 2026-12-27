#if DEBUG
import SwiftUI

struct PBListView: View {
    let store: ProtoStore
    let model: PBModel
    let zoom: Namespace.ID

    @State private var position = ScrollPosition(edge: .top)
    @State private var pull: CGFloat = 0
    @State private var condensed = false
    @State private var armedTick = 0

    private let threshold: CGFloat = 80

    init(store: ProtoStore, model: PBModel, zoom: Namespace.ID) {
        self.store = store
        self.model = model
        self.zoom = zoom
    }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                PBHeadline(store: store)
                PBFilterBar(store: store, model: model)
                groups
                PBAhead(store: store, model: model)
            }
            .padding(.horizontal, PBTheme.margin)
            .padding(.bottom, 32)
        }
        .scrollPosition($position)
        .scrollBounceBehavior(.always)
        .onScrollGeometryChange(for: CGFloat.self) { geometry in
            max(0, -(geometry.contentOffset.y + geometry.contentInsets.top))
        } action: { _, value in
            pull = value
        }
        .onScrollGeometryChange(for: Bool.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top > 90
        } action: { _, value in
            withAnimation(.easeOut(duration: 0.2)) { condensed = value }
        }
        .onScrollPhaseChange { old, new in
            if old == .interacting && new != .interacting && pull > threshold {
                withAnimation(model.spring) { model.finding = true }
            }
        }
        .onChange(of: pull > threshold) { _, armed in
            if armed { armedTick += 1 }
        }
        .sensoryFeedback(.impact(weight: .light), trigger: armedTick)
        .onChange(of: store.command) { _, command in
            scroll(command)
        }
        .overlay(alignment: .top) { pullHint }
        .overlay(alignment: .top) { compactBar }
    }

    private func scroll(_ command: ProtoCommand?) {
        guard model.tab == .list, model.path.isEmpty else { return }
        if case .scroll(let toBottom)? = command?.action {
            withAnimation(.smooth(duration: 1.0)) {
                position.scrollTo(edge: toBottom ? .bottom : .top)
            }
        }
    }

    private var groups: some View {
        let list = store.pbGroups(model.filter)
        return VStack(alignment: .leading, spacing: 0) {
            ForEach(list) { group in
                PBGroupView(group: group, store: store, model: model, zoom: zoom)
            }
            if list.isEmpty { empty }
        }
    }

    private var empty: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("何もありません")
                .font(.title3.weight(.semibold))
                .foregroundStyle(PBTheme.ink)
            Text("「\(model.filter.label)」の課題はありません。")
                .font(.subheadline)
                .foregroundStyle(PBTheme.ink3)
        }
        .padding(.vertical, 40)
    }

    @ViewBuilder
    private var pullHint: some View {
        if pull > 8 {
            let progress = min(1, pull / threshold)
            VStack(spacing: 6) {
                Text(progress >= 1 ? "離すと探せます" : "引いて探す")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(progress >= 1 ? PBTheme.ai : PBTheme.ink3)
                Capsule()
                    .fill(PBTheme.ai)
                    .frame(width: 120 * progress, height: 2)
            }
            .opacity(Double(progress))
            .padding(.top, 2)
            .accessibilityHidden(true)
        }
    }

    @ViewBuilder
    private var compactBar: some View {
        if condensed, let next = store.next {
            HStack(spacing: 10) {
                Text(store.remainingText(next))
                    .font(.footnote.weight(.bold).monospacedDigit())
                    .foregroundStyle(PBTheme.shu)
                Text(next.title)
                    .font(.footnote)
                    .foregroundStyle(PBTheme.ink2)
                    .lineLimit(1)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, PBTheme.margin)
            .padding(.vertical, 10)
            .background(PBTheme.paper)
            .overlay(alignment: .bottom) { PBTheme.hair.frame(height: 0.5) }
            .transition(.opacity)
            .accessibilityElement(children: .combine)
        }
    }
}

/// 冒頭の一言。次の締切までを大きな数字で
struct PBHeadline: View {
    let store: ProtoStore
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ScaledMetric(relativeTo: .largeTitle) private var big: CGFloat = 76

    var body: some View {
        let still = reduceMotion
        VStack(alignment: .leading, spacing: 4) {
            Text("\(store.relativeDay(store.today))　\(store.date(store.today))")
                .font(.footnote)
                .foregroundStyle(PBTheme.ink3)
            number
            summary
        }
        .padding(.top, 20)
        .padding(.bottom, 24)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .scrollTransition(.interactive, axis: .vertical) { content, phase in
            content
                .opacity(phase.isIdentity ? 1 : 0.15)
                .scaleEffect((phase.isIdentity || still) ? 1 : 0.9, anchor: .leading)
        }
    }

    @ViewBuilder
    private var number: some View {
        if let next = store.next {
            let remaining = store.remaining(next)
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text("あと")
                    .font(.title3)
                    .foregroundStyle(PBTheme.ink2)
                Text(remaining.value)
                    .font(.system(size: big, weight: .light, design: .serif))
                    .foregroundStyle(PBTheme.ink)
                    .contentTransition(.numericText())
                Text(remaining.unit)
                    .font(.title3)
                    .foregroundStyle(PBTheme.ink2)
            }
        } else {
            Text("締切はありません")
                .font(.title.weight(.light))
                .foregroundStyle(PBTheme.ink)
        }
    }

    private var summary: some View {
        let count = store.tasks(.pending).count
        let late = store.overdue.count
        return HStack(spacing: 12) {
            Text("未提出 \(count)件")
                .foregroundStyle(PBTheme.ink2)
                .contentTransition(.numericText())
            if late > 0 {
                Label("超過 \(late)件", systemImage: "exclamationmark.circle")
                    .foregroundStyle(PBTheme.shu)
            }
        }
        .font(.subheadline)
    }
}

/// 絞り込み。言葉と件数と下線
struct PBFilterBar: View {
    let store: ProtoStore
    let model: PBModel
    @Namespace private var line

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 22) { items }
            VStack(alignment: .leading, spacing: 0) { items }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(alignment: .bottom) { PBTheme.hair.frame(height: 0.5) }
    }

    private var items: some View {
        ForEach(ProtoFilter.allCases) { filter in
            item(filter)
        }
    }

    private func item(_ filter: ProtoFilter) -> some View {
        let on = model.filter == filter
        let count = store.tasks(filter).count
        return Button {
            model.select(filter: filter)
        } label: {
            HStack(spacing: 5) {
                Text(filter.label)
                    .font(.subheadline.weight(on ? .bold : .regular))
                Text("\(count)")
                    .font(.caption.monospacedDigit())
                    .contentTransition(.numericText())
            }
            .foregroundStyle(on ? PBTheme.ink : PBTheme.ink3)
            .fixedSize()
            .frame(minHeight: 44)
            .overlay(alignment: .bottom) {
                if on {
                    Rectangle()
                        .fill(PBTheme.ai)
                        .frame(height: 2)
                        .matchedGeometryEffect(id: "filter", in: line)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle())
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// 左に日付の欄、右に課題
struct PBGroupView: View {
    let group: PBGroup
    let store: ProtoStore
    let model: PBModel
    let zoom: Namespace.ID

    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ScaledMetric(relativeTo: .title) private var column: CGFloat = 50

    var body: some View {
        Group {
            if typeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: 4) {
                    date
                    rows
                }
            } else {
                HStack(alignment: .top, spacing: 4) {
                    date.frame(width: column, alignment: .leading)
                    rows
                }
            }
        }
        .padding(.top, 14)
    }

    private var date: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(group.big)
                .font(.system(.title, design: .serif))
            Text(group.small)
                .font(.caption2.weight(.semibold))
        }
        .foregroundStyle(group.hot ? PBTheme.shu : PBTheme.ink2)
        .padding(.top, 6)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    private var rowTransition: AnyTransition {
        if reduceMotion { return AnyTransition.opacity }
        let enter = AnyTransition.opacity.combined(with: .offset(y: 12))
        let leave = AnyTransition.opacity.combined(with: .offset(x: 40))
        return AnyTransition.asymmetric(insertion: enter, removal: leave)
    }

    private var rows: some View {
        let still = reduceMotion
        return VStack(alignment: .leading, spacing: 2) {
            ForEach(group.items) { task in
                PBRow(task: task, store: store, model: model, zoom: zoom)
                    .scrollTransition(.interactive, axis: .vertical) { content, phase in
                        content
                            .opacity(phase.isIdentity ? 1 : 0.3)
                            .offset(y: (phase.isIdentity || still) ? 0 : phase.value * 10)
                    }
                    .transition(rowTransition)
            }
        }
    }
}

/// 1 件の行。押すと、その場で開いてカードになる
struct PBRow: View {
    let task: ProtoTask
    let store: ProtoStore
    let model: PBModel
    let zoom: Namespace.ID

    @Environment(\.dynamicTypeSize) private var typeSize

    private var expanded: Bool { model.expandedID == task.id }
    private var completing: Bool { model.completing.contains(task.id) }
    private var sourceID: String { "list-\(task.id)" }

    /// ほかの 1 件が開いている間は、少し引いて見せる
    private var dimmed: Bool { model.expandedID != nil && !expanded }

    var body: some View {
        HStack(alignment: .top, spacing: 2) {
            checkButton
            VStack(alignment: .leading, spacing: 0) {
                titleButton
                if expanded {
                    PBRowActions(task: task, store: store, model: model, sourceID: sourceID)
                        .transition(.opacity)
                }
            }
        }
        .padding(.horizontal, expanded ? 8 : 0)
        .padding(.vertical, expanded ? 10 : 0)
        .background { surface }
        .padding(.horizontal, expanded ? -8 : 0)
        .padding(.vertical, expanded ? 10 : 0)
        .opacity(dimmed ? 0.55 : 1)
        .matchedTransitionSource(id: sourceID, in: zoom) { source in
            source.clipShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
        }
        .contextMenu { menu }
    }

    private var surface: some View {
        RoundedRectangle(cornerRadius: 18, style: .continuous)
            .fill(PBTheme.card)
            .shadow(color: .black.opacity(expanded ? 0.14 : 0), radius: 18, y: 8)
            .opacity(expanded ? 1 : 0)
    }

    private var checkButton: some View {
        let kind = store.pbGlyph(task, completing: completing)
        return Button {
            if task.status == .muted {
                model.toggleMute(task.id, store: store)
            } else {
                model.toggleDone(task.id, store: store)
            }
        } label: {
            PBGlyph(kind: kind, pressure: store.pbPie(task))
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle(radius: 22))
        .accessibilityLabel(checkLabel)
    }

    private var checkLabel: String {
        switch task.status {
        case .pending: return "\(task.title)を提出済みにする"
        case .done: return "\(task.title)を未提出に戻す"
        case .muted: return "\(task.title)のミュートを解除する"
        }
    }

    private var titleButton: some View {
        Button {
            model.expand(task.id)
        } label: {
            titleLabel
                .padding(.vertical, 11)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle())
        .accessibilityHint(expanded ? "閉じます" : "開いて操作を表示します")
    }

    @ViewBuilder
    private var titleLabel: some View {
        if typeSize.isAccessibilitySize {
            VStack(alignment: .leading, spacing: 4) {
                texts
                time
            }
        } else {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                texts
                Spacer(minLength: 0)
                time
            }
        }
    }

    private var texts: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(task.title)
                .font(.body.weight(expanded ? .semibold : .regular))
                .foregroundStyle(completing ? PBTheme.ink3 : PBTheme.ink)
                .strikethrough(completing, color: PBTheme.shu)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            Text(meta)
                .font(.caption)
                .foregroundStyle(PBTheme.ink3)
        }
    }

    private var meta: String {
        let course = store.course(task.courseID).short
        if task.isQuiz { return "\(course)・小テスト" }
        if task.hasForm { return "\(course)・フォーム" }
        return course
    }

    @ViewBuilder
    private var time: some View {
        if let due = task.due {
            let urgency = store.urgency(task)
            let hot = urgency == .soon || urgency == .overdue
            VStack(alignment: typeSize.isAccessibilitySize ? .leading : .trailing, spacing: 3) {
                Text(store.time(due))
                    .font(.subheadline.monospacedDigit())
                    .foregroundStyle(PBTheme.ink2)
                if task.status == .pending {
                    Text(store.remainingText(task))
                        .font(.caption2.weight(hot ? .bold : .regular))
                        .foregroundStyle(hot ? PBTheme.shu : PBTheme.ink3)
                }
            }
            .fixedSize()
        }
    }

    @ViewBuilder
    private var menu: some View {
        Button {
            model.toggleDone(task.id, store: store)
        } label: {
            Label(task.status == .done ? "未提出に戻す" : "提出済みにする", systemImage: "checkmark")
        }
        Button {
            model.toggleMute(task.id, store: store)
        } label: {
            Label(task.status == .muted ? "ミュートを解除" : "ミュート", systemImage: "bell.slash")
        }
        Button {
            model.open(task.id, source: sourceID)
        } label: {
            Label("ページを開く", systemImage: "arrow.up.left.and.arrow.down.right")
        }
    }
}

/// 開いたカードの中身
struct PBRowActions: View {
    let task: ProtoTask
    let store: ProtoStore
    let model: PBModel
    let sourceID: String

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(task.paragraphs.first ?? "")
                .font(.subheadline)
                .foregroundStyle(PBTheme.ink2)
                .lineSpacing(4)
                .lineLimit(3)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 4) { buttons }
                VStack(alignment: .leading, spacing: 0) { buttons }
            }
        }
        .padding(.bottom, 2)
    }

    @ViewBuilder
    private var buttons: some View {
        action("ページを開く", symbol: "arrow.up.left.and.arrow.down.right") {
            model.open(task.id, source: sourceID)
        }
        action(task.status == .muted ? "解除" : "ミュート", symbol: "bell.slash") {
            model.toggleMute(task.id, store: store)
        }
    }

    private func action(_ label: String, symbol: String, run: @escaping () -> Void) -> some View {
        Button(action: run) {
            Label(label, systemImage: symbol)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(PBTheme.ai)
                .fixedSize()
                .frame(minHeight: 44)
                .padding(.trailing, 12)
                .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle())
    }
}

/// 一覧の下に、この先 1 週間の見通し
struct PBAhead: View {
    let store: ProtoStore
    let model: PBModel

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("この先の 7 日")
                .font(.footnote.weight(.semibold))
                .foregroundStyle(PBTheme.ink3)
                .padding(.bottom, 8)
                .accessibilityAddTraits(.isHeader)
            ForEach(0..<7, id: \.self) { offset in
                row(offset)
            }
        }
        .padding(.top, 48)
    }

    private func row(_ offset: Int) -> some View {
        let date = store.day(offset)
        return Button {
            model.select(day: offset)
            model.select(tab: .calendar)
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text(store.date(date))
                    .font(.subheadline.monospacedDigit())
                    .foregroundStyle(PBTheme.ink2)
                Spacer(minLength: 0)
                Text(summary(date))
                    .font(.caption)
                    .foregroundStyle(PBTheme.ink3)
                    .multilineTextAlignment(.trailing)
            }
            .frame(minHeight: 44)
            .contentShape(Rectangle())
            .overlay(alignment: .bottom) { PBTheme.hair.frame(height: 0.5) }
        }
        .buttonStyle(PBPressStyle())
        .accessibilityHint("暦でこの日を開きます")
    }

    private func summary(_ date: Date) -> String {
        var parts: [String] = []
        if let holiday = store.holiday(on: date) { parts.append(holiday) }
        let lessons = store.lessons(on: date).count
        let events = store.events(on: date).count
        let dues = store.due(on: date).count
        if lessons > 0 { parts.append("授業 \(lessons)") }
        if events > 0 { parts.append("予定 \(events)") }
        if dues > 0 { parts.append("締切 \(dues)") }
        return parts.isEmpty ? "—" : parts.joined(separator: "　")
    }
}
#endif
