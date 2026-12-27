#if DEBUG
import SwiftUI

struct PCGroup: Identifiable {
    let id: String
    let title: String
    let symbol: String
    let tasks: [ProtoTask]
}

/// 一覧：「次の 1 件」の大きな水位の板と、締切の近さで分けた流れ
struct PCListScreen: View {
    let store: ProtoStore
    let filter: ProtoFilter
    let zoom: Namespace.ID
    @Binding var position: ScrollPosition
    let onOpen: (String) -> Void
    let onToggle: (String) -> Void
    let onMute: (String) -> Void

    /// 上の大きな見出しを過ぎたら、ガラスの小さな帯を出す
    @State var compact = false
    @State var scrolled: Double = 0
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var hero: ProtoTask? {
        filter == .pending ? store.next : nil
    }

    private var tone: PCTone {
        switch filter {
        case .pending:
            if let hero { return PCTone.of(hero, store: store) }
            return .calm
        case .done: return .done
        case .muted: return .muted
        }
    }

    var body: some View {
        ZStack(alignment: .top) {
            PCBackground(tone: tone, drift: reduceMotion ? 0 : scrolled)
            scroller
            if compact { miniBar }
        }
    }

    private var scroller: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 12) {
                heading
                if let hero { heroCard(hero) }
                ForEach(groups) { group in
                    section(group)
                }
                if groups.isEmpty && hero == nil { empty }
            }
            .padding(.horizontal, 16)
            .padding(.bottom, 160)
        }
        .scrollPosition($position)
        .onScrollGeometryChange(for: Bool.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top > 90
        } action: { _, value in
            withAnimation(.spring(duration: 0.45, bounce: 0.3)) { compact = value }
        }
        .onScrollGeometryChange(for: Double.self) { geometry in
            let y = geometry.contentOffset.y + geometry.contentInsets.top
            let step = (min(max(y / 400, 0), 1) * 8).rounded()
            return Double(step) / 8
        } action: { _, value in
            withAnimation(.smooth(duration: 0.6)) { scrolled = value }
        }
    }

    private var heading: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(store.date(store.today))
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.secondary)
            Text(headline)
                .font(.largeTitle.weight(.heavy))
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
        }
        .padding(.top, 12)
        .padding(.bottom, 8)
        .padding(.trailing, 44)
    }

    private var headline: String {
        switch filter {
        case .pending: return "あと\(store.tasks(.pending).count)つ"
        case .done: return "提出できた\(store.tasks(.done).count)つ"
        case .muted: return "静かにした\(store.tasks(.muted).count)つ"
        }
    }

    private var miniBar: some View {
        Button {
            if let hero {
                onOpen(hero.id)
            } else {
                withAnimation(.smooth) { position.scrollTo(edge: .top) }
            }
        } label: {
            HStack(spacing: 8) {
                Image(systemName: hero == nil ? "arrow.up" : "flame.fill")
                    .foregroundStyle(tone.accent(scheme))
                Text(miniText)
                    .lineLimit(1)
            }
            .font(.subheadline.weight(.bold))
            .padding(.horizontal, 18)
            .frame(minHeight: 44)
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: Capsule())
        .glassEffectTransition(.materialize)
        .padding(.horizontal, 56)
        .padding(.top, 4)
        .transition(barTransition)
    }

    private var miniText: String {
        if let hero { return "\(store.remainingText(hero))・\(hero.title)" }
        return "\(filter.label) \(store.tasks(filter).count)件"
    }

    private var barTransition: AnyTransition {
        if reduceMotion { return AnyTransition.opacity }
        return AnyTransition.scale(scale: 0.6, anchor: .top).combined(with: .opacity)
    }

    private var rowTransition: AnyTransition {
        if reduceMotion { return AnyTransition.opacity }
        let removal = AnyTransition.scale(scale: 0.5).combined(with: .opacity)
        return AnyTransition.asymmetric(insertion: .opacity, removal: removal)
    }

    // MARK: - 次の 1 件

    private func heroCard(_ task: ProtoTask) -> some View {
        PCHeroCard(store: store, task: task, onOpen: onOpen, onToggle: onToggle)
            .matchedTransitionSource(id: task.id, in: zoom) { source in
                source.clipShape(RoundedRectangle(cornerRadius: 32, style: .continuous))
            }
            .contextMenu {
                Button("ミュート", systemImage: "bell.slash") { onMute(task.id) }
            }
            .accessibilityAction(named: "ミュート") { onMute(task.id) }
    }

    // MARK: - 区分

    private var groups: [PCGroup] {
        let items = store.tasks(filter).filter { $0.id != hero?.id }
        switch filter {
        case .done:
            return make([("done", "提出済み", "checkmark", items)])
        case .muted:
            return make([("muted", "ミュート中", "bell.slash", items)])
        case .pending:
            return make([
                ("over", "締切を過ぎた", "exclamationmark.triangle", pick(items, [.overdue])),
                ("soon", "24時間以内", "flame", pick(items, [.soon])),
                ("near", "3日以内", "hourglass", pick(items, [.near])),
                ("later", "その先", "water.waves", pick(items, [.normal])),
                ("none", "締切なし", "infinity", pick(items, [.none])),
            ])
        }
    }

    private func pick(_ items: [ProtoTask], _ wanted: [ProtoUrgency]) -> [ProtoTask] {
        items.filter { wanted.contains(store.urgency($0)) }
    }

    private func make(_ rows: [(String, String, String, [ProtoTask])]) -> [PCGroup] {
        rows.compactMap { row in
            if row.3.isEmpty { return nil }
            return PCGroup(id: row.0, title: row.1, symbol: row.2, tasks: row.3)
        }
    }

    private func section(_ group: PCGroup) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label(group.title, systemImage: group.symbol)
                .font(.headline)
                .padding(.top, 14)
                .padding(.leading, 6)
                .accessibilityAddTraits(.isHeader)
            ForEach(group.tasks) { task in
                row(task)
            }
        }
    }

    private func row(_ task: ProtoTask) -> some View {
        let still = reduceMotion
        return PCTaskRow(store: store, task: task, onOpen: onOpen, onToggle: onToggle)
            .matchedTransitionSource(id: task.id, in: zoom) { source in
                source.clipShape(RoundedRectangle(cornerRadius: 26, style: .continuous))
            }
            .contextMenu {
                Button(task.status == .muted ? "ミュート解除" : "ミュート", systemImage: "bell.slash") {
                    onMute(task.id)
                }
            }
            .accessibilityAction(named: task.status == .muted ? "ミュート解除" : "ミュート") {
                onMute(task.id)
            }
            .scrollTransition(.interactive) { content, phase in
                content
                    .scaleEffect(phase.isIdentity || still ? 1 : 0.92)
                    .opacity(phase.isIdentity ? 1 : 0.6)
            }
            .transition(rowTransition)
    }

    private var empty: some View {
        ContentUnavailableView(
            "ここには何もありません",
            systemImage: "drop",
            description: Text("下の雫から別の区分を選べます。")
        )
        .padding(.top, 40)
    }
}

struct PCHeroCard: View {
    let store: ProtoStore
    let task: ProtoTask
    let onOpen: (String) -> Void
    let onToggle: (String) -> Void

    @Environment(\.colorScheme) private var scheme
    @ScaledMetric(relativeTo: .largeTitle) private var numberSize: CGFloat = 76

    private var accent: Color { PCTone.of(task, store: store).accent(scheme) }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Button { onOpen(task.id) } label: { summary }
                .buttonStyle(PCPressStyle())
            Button { onToggle(task.id) } label: {
                Label("提出済みにする", systemImage: "checkmark")
                    .font(.headline)
                    .foregroundStyle(accent)
                    .frame(maxWidth: .infinity, minHeight: 48)
                    .background(accent.opacity(0.14), in: Capsule())
                    .contentShape(Capsule())
            }
            .buttonStyle(PCPressStyle())
        }
        .padding(20)
        .background(alignment: .bottom) { water }
        .pcSlab(32)
    }

    private var summary: some View {
        let remaining = store.remaining(task)
        return VStack(alignment: .leading, spacing: 6) {
            Label("次の締切", systemImage: "flame.fill")
                .font(.subheadline.weight(.bold))
                .foregroundStyle(accent)
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(remaining.value)
                    .font(.system(size: numberSize, weight: .heavy, design: .rounded))
                    .monospacedDigit()
                    .lineLimit(1)
                    .minimumScaleFactor(0.5)
                Text(remaining.unit)
                    .font(.title2.weight(.bold))
            }
            Text(task.title)
                .font(.title3.weight(.bold))
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            Text("\(store.course(task.courseID).short)・\(store.relativeDay(task.due ?? store.today)) \(store.time(task.due))まで")
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var water: some View {
        GeometryReader { proxy in
            let level = 0.12 + 0.5 * store.pressure(task)
            PCWave(level: level, phase: 0.6)
                .fill(accent.opacity(0.16))
                .frame(width: proxy.size.width, height: proxy.size.height)
        }
        .clipShape(RoundedRectangle(cornerRadius: 32, style: .continuous))
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

struct PCTaskRow: View {
    let store: ProtoStore
    let task: ProtoTask
    let onOpen: (String) -> Void
    let onToggle: (String) -> Void

    @Environment(\.colorScheme) private var scheme

    private var accent: Color { PCTone.of(task, store: store).accent(scheme) }

    var body: some View {
        HStack(alignment: .center, spacing: 8) {
            Button { onOpen(task.id) } label: { info }
                .buttonStyle(PCPressStyle())
            toggle
        }
        .padding(.vertical, 14)
        .padding(.leading, 18)
        .padding(.trailing, 10)
        .pcSlab(26)
    }

    private var info: some View {
        VStack(alignment: .leading, spacing: 5) {
            PCUrgencyTag(task: task, store: store)
            Text(task.title)
                .font(.body.weight(.semibold))
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            Text(meta)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.leading)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var meta: String {
        var text = store.course(task.courseID).short
        if task.due != nil {
            text += "・\(store.date(task.due)) \(store.time(task.due))"
        }
        if task.isQuiz { text += "・小テスト" }
        return text
    }

    private var toggle: some View {
        let done = task.status == .done
        return Button { onToggle(task.id) } label: {
            Image(systemName: done ? "checkmark.circle.fill" : "circle")
                .font(.title)
                .foregroundStyle(accent)
                .contentTransition(.symbolEffect(.replace))
                .frame(minWidth: 52, minHeight: 52)
                .contentShape(Circle())
        }
        .buttonStyle(PCPressStyle())
        .accessibilityLabel(done ? "未提出に戻す" : "提出済みにする")
        .accessibilityValue(task.title)
    }
}
#endif
