#if DEBUG
import SwiftUI

private struct PDGroup: Identifiable {
    let id: String
    let tasks: [ProtoTask]
}

/// 課題の一覧。締切の熱さで束ね、右へ払うと完了、左へ払うとミュート
struct PDListView: View {
    let store: ProtoStore
    let model: PDModel
    let space: Namespace.ID
    @State private var scrollY: CGFloat = 0
    @State private var position = ScrollPosition(edge: .top)
    @ScaledMetric(relativeTo: .largeTitle) private var heroHeight: CGFloat = 112

    init(store: ProtoStore, model: PDModel, space: Namespace.ID) {
        self.store = store
        self.model = model
        self.space = space
    }

    private var headerHeight: CGFloat { min(heroHeight, 170) + 126 }

    /// 0 = 開いた見出し、1 = 畳んだ見出し
    private var collapse: CGFloat {
        min(1, max(0, scrollY / min(heroHeight, 170)))
    }

    var body: some View {
        ZStack(alignment: .top) {
            scroll
            PDListHeader(
                store: store, model: model,
                collapse: collapse, heroHeight: min(heroHeight, 170)
            )
        }
    }

    private var scroll: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                ForEach(groups) { group in
                    groupTitle(group)
                    ForEach(group.tasks) { task in
                        PDCard(store: store, model: model, space: space, task: task)
                            .transition(.scale(scale: 0.9).combined(with: .opacity))
                    }
                }
                if groups.isEmpty { empty }
            }
            .padding(.horizontal, 16)
            .padding(.top, headerHeight)
            .padding(.bottom, 180)
        }
        .scrollPosition($position)
        .onScrollGeometryChange(for: CGFloat.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top
        } action: { _, value in
            scrollY = value
        }
        .onChange(of: model.scrollTick) { _, _ in
            if model.openID != nil || model.onCalendar { return }
            withAnimation(.smooth(duration: 0.9)) {
                position.scrollTo(edge: model.scrollToBottom ? .bottom : .top)
            }
        }
    }

    private func groupTitle(_ group: PDGroup) -> some View {
        HStack {
            Text(group.id).font(.headline)
            Text("\(group.tasks.count)")
                .font(.headline.monospacedDigit())
                .foregroundStyle(.secondary)
                .contentTransition(.numericText())
        }
        .padding(.top, 8)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    private var empty: some View {
        VStack(spacing: 10) {
            Image(systemName: "hand.thumbsup.fill").font(.largeTitle)
            Text("ここには何もありません").font(.headline)
        }
        .foregroundStyle(.secondary)
        .frame(maxWidth: .infinity)
        .padding(.top, 60)
    }

    private var groups: [PDGroup] {
        let all = store.tasks(model.filter)
        if model.filter != .pending {
            return all.isEmpty ? [] : [PDGroup(id: model.filter.label, tasks: all)]
        }
        let order = ["締切を過ぎた", "今日と明日", "そのあと", "締切なし"]
        return order.compactMap { name in
            let tasks = all.filter { bucket($0) == name }
            return tasks.isEmpty ? nil : PDGroup(id: name, tasks: tasks)
        }
    }

    private func bucket(_ task: ProtoTask) -> String {
        guard let due = task.due else { return "締切なし" }
        if due < store.now { return "締切を過ぎた" }
        if due < store.day(2) { return "今日と明日" }
        return "そのあと"
    }
}

/// スクロールで縮む見出し。次の締切を大きく出し、畳むと 1 行になる
struct PDListHeader: View {
    let store: ProtoStore
    let model: PDModel
    let collapse: CGFloat
    let heroHeight: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var heroScale: CGFloat {
        reduceMotion ? 1 : 1 - collapse * 0.25
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            titleRow
            hero
                .scaleEffect(heroScale, anchor: .topLeading)
                .opacity(1 - collapse * 1.4)
                .frame(height: heroHeight * (1 - collapse), alignment: .top)
                .clipped()
            PDFilterBar(model: model)
        }
        .padding(.horizontal, 16)
        .padding(.top, 8)
        .padding(.bottom, 8)
        .background {
            PDTheme.background.opacity(0.96).ignoresSafeArea(edges: .top)
        }
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
    }

    private var titleRow: some View {
        HStack(spacing: 10) {
            Text("課題")
                .font(.title2.weight(.heavy))
                .accessibilityAddTraits(.isHeader)
            if collapse > 0.6, let next = store.next {
                Text("次は\(store.remainingText(next))")
                    .font(.subheadline.weight(.bold))
                    .foregroundStyle(PDTheme.urgency(store.urgency(next)))
                    .transition(.opacity)
            }
            Spacer()
            doneBadge
        }
        .animation(.snappy, value: collapse > 0.6)
        .padding(.trailing, 40)
    }

    private var doneBadge: some View {
        Label("\(store.tasks(.done).count)", systemImage: "checkmark.seal.fill")
            .font(.subheadline.weight(.bold).monospacedDigit())
            .foregroundStyle(PDTheme.good)
            .contentTransition(.numericText())
            .phaseAnimator([1.0, 1.4, 1.0], trigger: model.burst) { content, scale in
                content.scaleEffect(scale)
            } animation: { _ in
                .spring(duration: 0.26, bounce: 0.5)
            }
            .accessibilityLabel("提出済み \(store.tasks(.done).count)件")
    }

    @ViewBuilder
    private var hero: some View {
        if let next = store.next {
            PDHero(store: store, task: next)
        } else {
            Text("次の締切はありません").font(.title3.weight(.bold))
        }
    }
}

private struct PDHero: View {
    let store: ProtoStore
    let task: ProtoTask

    private var color: Color { PDTheme.urgency(store.urgency(task)) }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text("あと").font(.headline)
                Text(store.remaining(task).value)
                    .font(.system(.largeTitle, design: .rounded).weight(.black).monospacedDigit())
                    .scaleEffect(1.6, anchor: .bottomLeading)
                    .padding(.trailing, 24)
                    .contentTransition(.numericText())
                Text(store.remaining(task).unit).font(.headline)
            }
            .foregroundStyle(color)
            .padding(.top, 14)
            Text(task.title)
                .font(.subheadline.weight(.semibold))
                .lineLimit(2)
                .padding(.top, 6)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

/// 3 つの区分。押すか、指でなぞって選ぶ
struct PDFilterBar: View {
    let model: PDModel
    @Namespace private var pill
    @State private var width: CGFloat = 1

    var body: some View {
        HStack(spacing: 4) {
            ForEach(ProtoFilter.allCases) { filter in
                segment(filter)
            }
        }
        .padding(4)
        .background(PDTheme.card, in: Capsule())
        .onGeometryChange(for: CGFloat.self) { proxy in
            proxy.size.width
        } action: { value in
            width = value
        }
        .highPriorityGesture(scrub)
    }

    private func segment(_ filter: ProtoFilter) -> some View {
        let selected = model.filter == filter
        return Button {
            model.setFilter(filter)
        } label: {
            Text(filter.label)
                .font(.subheadline.weight(.bold))
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .foregroundStyle(selected ? PDTheme.onAccent : Color.primary)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background {
                    if selected {
                        Capsule()
                            .fill(PDTheme.accent)
                            .matchedGeometryEffect(id: "pill", in: pill)
                    }
                }
                .contentShape(Capsule())
        }
        .buttonStyle(PDPressStyle(depth: 0.92))
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private var scrub: some Gesture {
        DragGesture(minimumDistance: 8)
            .onChanged { value in
                let all = ProtoFilter.allCases
                let raw = Int(value.location.x / max(1, width) * CGFloat(all.count))
                let index = min(all.count - 1, max(0, raw))
                model.setFilter(all[index])
            }
    }
}
#endif
