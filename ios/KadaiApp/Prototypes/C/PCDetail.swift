#if DEBUG
import SwiftUI

/// 詳細：水位の球と説明の板。下の雫は状態に合わせて形を変える。
struct PCDetailScreen: View {
    let store: ProtoStore
    let id: String
    let onToggle: (String) -> Void
    let onMute: (String) -> Void

    @State var position = ScrollPosition(edge: .top)
    @State var compact = false
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Group {
            if let task = store.task(id) {
                content(task)
            } else {
                ContentUnavailableView("課題が見つかりません", systemImage: "questionmark")
            }
        }
        .navigationTitle("")
        .navigationBarTitleDisplayMode(.inline)
        .onChange(of: store.command) { _, command in
            guard let command else { return }
            if case .scroll(let toBottom) = command.action {
                let edge: Edge = toBottom ? .bottom : .top
                withAnimation(.smooth(duration: 1.0)) { position.scrollTo(edge: edge) }
            }
        }
    }

    private func content(_ task: ProtoTask) -> some View {
        let tone = PCTone.of(task, store: store)
        return ZStack(alignment: .top) {
            PCBackground(tone: tone, drift: compact && !reduceMotion ? 0.8 : -0.4)
            scroller(task)
            if compact { miniBar(task) }
        }
        .safeAreaBar(edge: .bottom) {
            PCActionDrops(store: store, task: task, onToggle: onToggle, onMute: onMute)
        }
    }

    private func scroller(_ task: ProtoTask) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                header(task)
                orb(task)
                facts(task)
                explanation(task)
                courseSlab(task)
            }
            .padding(.horizontal, 16)
            .padding(.bottom, 40)
        }
        .scrollPosition($position)
        .onScrollGeometryChange(for: Bool.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top > 150
        } action: { _, value in
            withAnimation(.spring(duration: 0.45, bounce: 0.3)) { compact = value }
        }
    }

    private func miniBar(_ task: ProtoTask) -> some View {
        HStack(spacing: 10) {
            PCUrgencyTag(task: task, store: store)
            Text(task.title)
                .font(.footnote.weight(.semibold))
                .lineLimit(1)
        }
        .padding(.horizontal, 16)
        .frame(minHeight: 40)
        .glassEffect(.regular, in: Capsule())
        .glassEffectTransition(.materialize)
        .padding(.horizontal, 24)
        .padding(.top, 4)
        .transition(barTransition)
        .accessibilityHidden(true)
    }

    private var barTransition: AnyTransition {
        if reduceMotion { return AnyTransition.opacity }
        return AnyTransition.move(edge: .top).combined(with: .opacity)
    }

    private func header(_ task: ProtoTask) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(store.course(task.courseID).name)
                .font(.subheadline.weight(.bold))
                .foregroundStyle(PCTone.of(task, store: store).accent(scheme))
            Text(task.title)
                .font(.title.weight(.heavy))
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
        }
        .padding(.top, 8)
    }

    private func orb(_ task: ProtoTask) -> some View {
        PCOrb(store: store, task: task)
            .frame(maxWidth: .infinity)
            .scrollTransition(.interactive) { [still = reduceMotion] effect, phase in
                effect
                    .scaleEffect(phase.isIdentity || still ? 1 : 0.6)
                    .opacity(phase.isIdentity ? 1 : 0.3)
            }
    }

    private func facts(_ task: ProtoTask) -> some View {
        VStack(spacing: 0) {
            fact("締切", value: deadline(task), symbol: "clock")
            Divider()
            fact("種類", value: task.isQuiz ? "小テスト" : "課題", symbol: task.isQuiz ? "questionmark.bubble" : "doc.text")
            if task.hasForm {
                Divider()
                fact("提出先", value: "フォーム", symbol: "list.bullet.rectangle")
            }
        }
        .padding(.horizontal, 18)
        .pcSlab()
    }

    private func deadline(_ task: ProtoTask) -> String {
        guard task.due != nil else { return "締切なし" }
        return "\(store.date(task.due)) \(store.time(task.due))"
    }

    private func fact(_ title: String, value: String, symbol: String) -> some View {
        HStack(spacing: 12) {
            Label(title, systemImage: symbol)
                .font(.subheadline)
                .foregroundStyle(.secondary)
            Spacer(minLength: 8)
            Text(value)
                .font(.body.weight(.semibold))
                .multilineTextAlignment(.trailing)
        }
        .frame(minHeight: 52)
        .accessibilityElement(children: .combine)
    }

    private func explanation(_ task: ProtoTask) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("やること")
                .font(.headline)
                .accessibilityAddTraits(.isHeader)
            ForEach(task.paragraphs, id: \.self) { paragraph in
                Text(paragraph)
                    .font(.body)
                    .lineSpacing(5)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(task.bullets, id: \.self) { bullet in
                Label(bullet, systemImage: "drop.fill")
                    .font(.body)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(20)
        .pcSlab()
    }

    private func courseSlab(_ task: ProtoTask) -> some View {
        let course = store.course(task.courseID)
        return VStack(spacing: 0) {
            fact("曜日時限", value: course.slot, symbol: "calendar")
            Divider()
            fact("教室", value: course.room, symbol: "mappin.and.ellipse")
        }
        .padding(.horizontal, 18)
        .pcSlab()
    }
}

/// 残り時間の球。締切が近いほど水が満ちる
struct PCOrb: View {
    let store: ProtoStore
    let task: ProtoTask

    @Environment(\.colorScheme) private var scheme
    @ScaledMetric(relativeTo: .largeTitle) private var size: CGFloat = 210
    @ScaledMetric(relativeTo: .largeTitle) private var numberSize: CGFloat = 64

    private var accent: Color { PCTone.of(task, store: store).accent(scheme) }

    private var level: Double {
        if task.status == .done { return 1.05 }
        return 0.08 + 0.72 * store.pressure(task)
    }

    var body: some View {
        ZStack {
            Circle().fill(Color(uiColor: .systemBackground).opacity(0.8))
            PCWave(level: level, phase: 1.2)
                .fill(accent.opacity(0.28))
                .clipShape(Circle())
            Circle().strokeBorder(accent.opacity(0.5), lineWidth: 2)
            label
        }
        .frame(width: min(size, 300), height: min(size, 300))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }

    private var spoken: String {
        if task.status == .done { return "提出済み" }
        return store.remainingText(task)
    }

    @ViewBuilder
    private var label: some View {
        if task.status == .done {
            VStack(spacing: 6) {
                Image(systemName: "checkmark")
                    .font(.system(size: numberSize, weight: .heavy))
                Text("提出済み").font(.headline)
            }
            .foregroundStyle(accent)
        } else {
            remaining
        }
    }

    private var remaining: some View {
        let value = store.remaining(task)
        return VStack(spacing: 0) {
            Text(value.value)
                .font(.system(size: numberSize, weight: .heavy, design: .rounded))
                .monospacedDigit()
                .lineLimit(1)
                .minimumScaleFactor(0.5)
            Text(value.unit)
                .font(.title3.weight(.bold))
        }
        .padding(12)
    }
}

/// 下の操作の雫。未提出：主ボタン＋「…」（押すと分裂）／提出済み：状態＋元に戻す
struct PCActionDrops: View {
    let store: ProtoStore
    let task: ProtoTask
    let onToggle: (String) -> Void
    let onMute: (String) -> Void

    @State private var expanded = false
    @State private var note = false
    @Namespace private var glass
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ScaledMetric(relativeTo: .body) private var height: CGFloat = 58

    private var glassShift: GlassEffectTransition {
        reduceMotion ? .materialize : .matchedGeometry
    }

    private var motion: Animation {
        reduceMotion ? .easeInOut(duration: 0.2) : .spring(duration: 0.5, bounce: 0.3)
    }

    var body: some View {
        GlassEffectContainer(spacing: 12) {
            VStack(alignment: .trailing, spacing: 12) {
                if note { noteDrop }
                if expanded && task.status == .pending { extraRow }
                mainRow
            }
        }
        .padding(.horizontal, 16)
        .padding(.bottom, 8)
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
        .onChange(of: task.status) { _, _ in
            withAnimation(motion) {
                expanded = false
                note = false
            }
        }
    }

    private var noteDrop: some View {
        Text("試作では Canvas を開きません")
            .font(.footnote)
            .padding(.horizontal, 16)
            .frame(minHeight: 40)
            .glassEffect(.regular, in: Capsule())
            .glassEffectID("note", in: glass)
            .glassEffectTransition(glassShift)
    }

    private var extraRow: some View {
        HStack(spacing: 12) {
            small("ミュート", symbol: "bell.slash", key: "mute") { onMute(task.id) }
            small("Canvas", symbol: "safari", key: "web") {
                withAnimation(motion) { note.toggle() }
            }
        }
    }

    private var mainRow: some View {
        HStack(spacing: 12) {
            primary
            secondary
        }
    }

    private var primaryTitle: String {
        switch task.status {
        case .pending: return "提出済みにする"
        case .done: return "提出済み"
        case .muted: return "ミュート中"
        }
    }

    private var primarySymbol: String {
        switch task.status {
        case .pending: return "checkmark"
        case .done: return "checkmark.seal.fill"
        case .muted: return "bell.slash.fill"
        }
    }

    private var primaryMaterial: Glass {
        let tone = PCTone.of(task, store: store)
        return .regular.tint(tone.accent(scheme).opacity(0.4)).interactive()
    }

    private var primary: some View {
        Button {
            if task.status == .pending { onToggle(task.id) }
        } label: {
            Label(primaryTitle, systemImage: primarySymbol)
                .font(.headline)
                .contentTransition(.symbolEffect(.replace))
                .frame(maxWidth: .infinity)
                .frame(height: height)
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .glassEffect(primaryMaterial, in: Capsule())
        .glassEffectID("main", in: glass)
    }

    @ViewBuilder
    private var secondary: some View {
        if task.status == .pending {
            moreButton
        } else {
            small("元に戻す", symbol: "arrow.uturn.backward", key: "back") {
                if task.status == .done { onToggle(task.id) } else { onMute(task.id) }
            }
        }
    }

    private var moreButton: some View {
        Button {
            withAnimation(motion) {
                expanded.toggle()
                note = false
            }
        } label: {
            Image(systemName: expanded ? "xmark" : "ellipsis")
                .font(.title3.weight(.bold))
                .contentTransition(.symbolEffect(.replace))
                .frame(width: height, height: height)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: Capsule())
        .glassEffectID("more", in: glass)
        .glassEffectTransition(glassShift)
        .accessibilityLabel(expanded ? "ほかの操作を閉じる" : "ほかの操作")
    }

    private func small(_ title: String, symbol: String, key: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(title, systemImage: symbol)
                .font(.subheadline.weight(.bold))
                .padding(.horizontal, 18)
                .frame(height: height)
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: Capsule())
        .glassEffectID(key, in: glass)
        .glassEffectTransition(glassShift)
    }
}
#endif
