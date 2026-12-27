#if DEBUG
import SwiftUI

private struct PAGroup: Identifiable {
    let id: String
    let title: String
    let tasks: [ProtoTask]
}

struct PAListScreen: View {
    let model: PAModel
    @Namespace var zoomSpace
    @State var position = ScrollPosition(edge: .top)

    private var store: ProtoStore { model.store }

    var body: some View {
        @Bindable var model = model
        NavigationStack(path: $model.taskPath) {
            scroll
                .navigationTitle("課題")
                .navigationSubtitle(subtitle)
                .navigationDestination(for: String.self) { id in
                    PADetailScreen(model: model, taskID: id, showsClose: false)
                        .modifier(PAZoom(id: id, namespace: zoomSpace))
                }
        }
    }

    private var subtitle: String {
        "\(store.date(store.now))　未提出 \(store.tasks(.pending).count)件"
    }

    private var scroll: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                PAFilterTiles(model: model)
                if groups.isEmpty {
                    empty
                } else {
                    ForEach(groups) { group in
                        section(group)
                    }
                }
            }
            .padding(.horizontal, 16)
            .padding(.top, 8)
            .padding(.bottom, 24)
        }
        .scrollPosition($position)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .background(Color(uiColor: .systemGroupedBackground))
        .safeAreaInset(edge: .bottom) { PAUndoToast(model: model) }
        .modifier(PAAutoScroll(store: store, isActive: isFront, position: $position))
    }

    private var isFront: Bool {
        model.tab == .tasks && model.taskPath.isEmpty && model.sheet == nil
    }

    private var empty: some View {
        ContentUnavailableView(
            "\(model.filter.label)の課題はありません",
            systemImage: "checkmark.circle",
            description: Text("上の区分を切り替えると、ほかの課題を見られます。")
        )
        .padding(.top, 40)
    }

    private func section(_ group: PAGroup) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(group.title)
                .font(.title3.bold())
                .padding(.horizontal, 4)
                .accessibilityAddTraits(.isHeader)
            ForEach(group.tasks) { task in
                PATaskCard(model: model, task: task, isHero: task.id == heroID)
                    .matchedTransitionSource(id: task.id, in: zoomSpace) { source in
                        source.clipShape(RoundedRectangle(cornerRadius: 26, style: .continuous))
                    }
                    .modifier(PARecede())
                    .transition(.scale(scale: 0.9).combined(with: .opacity))
            }
        }
    }

    private var heroID: String? {
        model.filter == .pending ? store.next?.id : nil
    }

    private var groups: [PAGroup] {
        if model.filter != .pending {
            let all = store.tasks(model.filter)
            if all.isEmpty { return [] }
            return [PAGroup(id: model.filter.rawValue, title: model.filter.label, tasks: all)]
        }
        let next = store.next
        let rest = store.upcoming.filter { $0.id != next?.id }
        let close = rest.filter { isClose($0) }
        let later = rest.filter { $0.due != nil && !isClose($0) }
        let undated = rest.filter { $0.due == nil }
        let candidates = [
            PAGroup(id: "next", title: "次の締切", tasks: next.map { [$0] } ?? []),
            PAGroup(id: "close", title: "3日以内", tasks: close),
            PAGroup(id: "later", title: "このあと", tasks: later),
            PAGroup(id: "over", title: "期限切れ", tasks: store.overdue),
            PAGroup(id: "undated", title: "締切なし", tasks: undated),
        ]
        return candidates.filter { !$0.tasks.isEmpty }
    }

    private func isClose(_ task: ProtoTask) -> Bool {
        let urgency = store.urgency(task)
        return urgency == .soon || urgency == .near
    }
}

/// リマインダーの上部にならった区分のタイル。数は数字が回って変わる
struct PAFilterTiles: View {
    let model: PAModel
    @Environment(\.dynamicTypeSize) private var typeSize
    @Namespace private var selection

    var body: some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(spacing: 10))
            : AnyLayout(HStackLayout(spacing: 10))
        layout {
            ForEach(ProtoFilter.allCases) { filter in
                tile(filter)
            }
        }
    }

    private func symbol(_ filter: ProtoFilter) -> String {
        switch filter {
        case .pending: return "tray.full.fill"
        case .done: return "checkmark.circle.fill"
        case .muted: return "bell.slash.fill"
        }
    }

    private func color(_ filter: ProtoFilter) -> Color {
        switch filter {
        case .pending: return .blue
        case .done: return .green
        case .muted: return .gray
        }
    }

    private func tile(_ filter: ProtoFilter) -> some View {
        let selected = model.filter == filter
        let count = model.store.tasks(filter).count
        let text: Color = selected ? .white : .primary
        let icon: Color = selected ? .white : color(filter)
        return Button {
            model.select(filter: filter)
        } label: {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Image(systemName: symbol(filter))
                        .font(.title3)
                        .foregroundStyle(icon)
                        .symbolEffect(.bounce, value: count)
                    Spacer(minLength: 4)
                    Text("\(count)")
                        .font(.title2.bold().monospacedDigit())
                        .contentTransition(.numericText(value: Double(count)))
                }
                Text(filter.label)
                    .font(.footnote.weight(.semibold))
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .foregroundStyle(text)
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background { tileBackground(filter, selected: selected) }
        }
        .buttonStyle(PAPressStyle())
        .accessibilityLabel("\(filter.label)、\(count)件")
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private func tileBackground(_ filter: ProtoFilter, selected: Bool) -> some View {
        ZStack {
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .fill(Color(uiColor: .secondarySystemGroupedBackground))
            if selected {
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .fill(color(filter).gradient)
                    .matchedGeometryEffect(id: "selected", in: selection)
            }
        }
    }
}

/// 天気の都市一覧にならった、空の色のカード。チェックと移動は別のボタン
struct PATaskCard: View {
    let model: PAModel
    let task: ProtoTask
    let isHero: Bool
    @Environment(\.colorScheme) var scheme
    @Environment(\.dynamicTypeSize) var typeSize
    @ScaledMetric(relativeTo: .largeTitle) var heroSize: CGFloat = 76
    @ScaledMetric(relativeTo: .largeTitle) var rowSize: CGFloat = 38

    private var store: ProtoStore { model.store }
    private var sky: PASky { PASky(task: task, urgency: store.urgency(task)) }
    private var checked: Bool { task.status == .done || model.completing.contains(task.id) }

    var body: some View {
        HStack(alignment: .top, spacing: 4) {
            checkButton
            NavigationLink(value: task.id) {
                content
            }
            .buttonStyle(PAPressStyle())
        }
        .padding(.leading, 6)
        .padding(.trailing, 18)
        .padding(.vertical, isHero ? 18 : 12)
        .foregroundStyle(.white)
        .background(sky.gradient(scheme), in: RoundedRectangle(cornerRadius: 26, style: .continuous))
        .contentShape(.contextMenuPreview, RoundedRectangle(cornerRadius: 26, style: .continuous))
        .contextMenu { menu }
    }

    private var checkButton: some View {
        Button {
            model.toggleDone(task.id)
        } label: {
            Image(systemName: checked ? "checkmark.circle.fill" : "circle")
                .font(.title)
                .contentTransition(.symbolEffect(.replace))
                .symbolEffect(.bounce, value: checked)
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PAPressStyle())
        .accessibilityLabel(checked ? "未提出に戻す" : "提出済みにする")
        .accessibilityHint(task.title)
    }

    @ViewBuilder
    private var menu: some View {
        Button(task.status == .done ? "未提出に戻す" : "提出済みにする", systemImage: "checkmark.circle") {
            model.toggleDone(task.id)
        }
        Button(task.status == .muted ? "ミュートを解除" : "ミュート", systemImage: "bell.slash") {
            model.toggleMute(task.id)
        }
    }

    private var content: some View {
        let stacked = typeSize.isAccessibilitySize || isHero
        let layout = stacked
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 10))
            : AnyLayout(HStackLayout(alignment: .center, spacing: 10))
        return layout {
            texts
                .frame(maxWidth: .infinity, alignment: .leading)
            number
            if isHero { pressureBar }
        }
        .padding(.top, 8)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var texts: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(store.course(task.courseID).short + (task.isQuiz ? "・小テスト" : ""))
                .font(.footnote.weight(.semibold))
                .opacity(0.9)
            Text(task.title)
                .font(isHero ? .title2.bold() : .headline)
                .multilineTextAlignment(.leading)
                .strikethrough(checked)
                .fixedSize(horizontal: false, vertical: true)
            Label(dueText, systemImage: sky.symbol)
                .font(.footnote.weight(.medium))
                .opacity(0.9)
        }
    }

    private var dueText: String {
        guard let due = task.due else { return sky.word }
        return "\(sky.word)　\(store.relativeDay(due)) \(store.time(due))"
    }

    @ViewBuilder
    private var number: some View {
        if task.due != nil {
            let remaining = store.remaining(task)
            HStack(alignment: .firstTextBaseline, spacing: 2) {
                Text(remaining.value)
                    .font(.system(size: isHero ? heroSize : rowSize, weight: isHero ? .thin : .light, design: .rounded))
                    .monospacedDigit()
                    .contentTransition(.numericText())
                Text(remaining.unit)
                    .font(isHero ? .title3.weight(.semibold) : .caption.weight(.semibold))
            }
            .fixedSize()
        }
    }

    private var pressureBar: some View {
        ProgressView(value: store.pressure(task))
            .tint(.white)
            .accessibilityLabel("締切までの1週間の経過")
    }
}
#endif
