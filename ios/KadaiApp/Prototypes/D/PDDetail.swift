#if DEBUG
import SwiftUI

/// カードがそのまま広がる層。1 枚の面が、元のカードの枠と全画面の枠を行き来する
struct PDDetailLayer: View {
    let store: ProtoStore
    let model: PDModel
    let space: Namespace.ID
    let insets: EdgeInsets
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(store: ProtoStore, model: PDModel, space: Namespace.ID, insets: EdgeInsets) {
        self.store = store
        self.model = model
        self.space = space
        self.insets = insets
    }

    var body: some View {
        GeometryReader { geo in
            ZStack {
                dim
                anchors
                if let id = model.openID, let task = store.task(id) {
                    shell(task, size: geo.size)
                        .id(task.id)
                }
            }
        }
    }

    private var pullAmount: CGFloat { min(1, model.pull / 400) }

    private var dim: some View {
        Color.black
            .opacity(model.expanded ? 0.4 * Double(1 - pullAmount) : 0)
            .allowsHitTesting(model.expanded)
            .accessibilityHidden(true)
    }

    private var anchors: some View {
        ZStack {
            Color.clear
                .matchedGeometryEffect(id: "full", in: space, isSource: true)
            // 一覧から消えた課題が吸い込まれる先
            Color.clear
                .frame(width: 60, height: 30)
                .matchedGeometryEffect(id: "sink", in: space, isSource: true)
                .frame(maxHeight: .infinity, alignment: .bottom)
                .padding(.bottom, insets.bottom + 20)
        }
        .allowsHitTesting(false)
    }

    private func collapsedKey(_ task: ProtoTask) -> String {
        if model.origin == "cal" {
            let shown = store.due(on: store.day(model.day)).contains { $0.id == task.id }
            return shown ? "cal-\(task.id)" : "sink"
        }
        let listed = task.status.rawValue == model.filter.rawValue && !task.isPastTerm
        return listed ? "list-\(task.id)" : "sink"
    }

    private func shell(_ task: ProtoTask, size: CGSize) -> some View {
        let full = model.expanded || reduceMotion
        let key = full ? "full" : collapsedKey(task)
        let scale = reduceMotion ? 1 : 1 - pullAmount * 0.18
        let drop = reduceMotion ? 0 : model.pull * 0.6
        return PDDetailSurface(
            store: store, model: model, task: task,
            size: size, insets: insets
        )
        .matchedGeometryEffect(id: key, in: space, isSource: false)
        .scaleEffect(scale)
        .offset(y: drop)
        .opacity(reduceMotion && !model.expanded ? 0 : 1)
        .allowsHitTesting(model.expanded)
        .shadow(color: .black.opacity(0.22), radius: 24, y: 10)
        .onAppear { PDDetailLayer.expand(model: model, reduceMotion: reduceMotion) }
    }

    static func expand(model: PDModel, reduceMotion: Bool) {
        if model.expanded { return }
        let animation: Animation = reduceMotion ? .easeOut(duration: 0.2) : .spring(duration: 0.5, bounce: 0.18)
        withAnimation(animation) { model.expanded = true }
    }

    static func close(model: PDModel, reduceMotion: Bool, velocity: CGFloat = 0) {
        if model.openID == nil { return }
        model.openSerial += 1
        let serial = model.openSerial
        let v = pdRelativeVelocity(velocity, distance: 300)
        var animation = Animation.interpolatingSpring(duration: 0.44, bounce: 0.12, initialVelocity: v)
        if reduceMotion { animation = .easeOut(duration: 0.2) }
        withAnimation(animation, completionCriteria: .logicallyComplete) {
            model.expanded = false
            model.pull = 0
        } completion: {
            if model.openSerial == serial { model.openID = nil }
        }
    }
}

/// 広がる面。閉じている時はカードの顔、開くと詳細
private struct PDDetailSurface: View {
    let store: ProtoStore
    let model: PDModel
    let task: ProtoTask
    let size: CGSize
    let insets: EdgeInsets

    private var radius: CGFloat {
        if !model.expanded { return 24 }
        return model.pull > 1 ? 44 : 0
    }

    var body: some View {
        PDTheme.card
            .overlay(alignment: .top) { detail }
            .overlay(alignment: .top) { face }
            .clipShape(RoundedRectangle(cornerRadius: radius, style: .continuous))
    }

    private var face: some View {
        PDCardFace(store: store, task: task)
            .opacity(model.expanded ? 0 : 1)
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }

    private var detail: some View {
        PDDetailContent(store: store, model: model, task: task, insets: insets)
            .frame(width: size.width, height: size.height)
            .opacity(model.expanded ? 1 : 0)
    }
}

private struct PDDetailContent: View {
    let store: ProtoStore
    let model: PDModel
    let task: ProtoTask
    let insets: EdgeInsets
    @State private var atTop = true
    @State private var armed = false
    @State private var position = ScrollPosition(edge: .top)
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var course: ProtoCourse { store.course(task.courseID) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                PDDetailHero(store: store, task: task)
                PDStagger(shown: model.expanded, index: 0) { explanation }
                PDStagger(shown: model.expanded, index: 1) { facts }
                PDStagger(shown: model.expanded, index: 2) { muteButton }
            }
            .padding(.horizontal, 20)
            .padding(.top, insets.top + 64)
            .padding(.bottom, 160)
        }
        .scrollPosition($position)
        .onScrollGeometryChange(for: Bool.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top <= 1
        } action: { _, value in
            atTop = value
        }
        .gesture(pullDown)
        .overlay(alignment: .top) { topBar }
        .overlay(alignment: .bottom) { slider }
        .accessibilityAction(.escape) { close() }
        .onChange(of: model.scrollTick) { _, _ in
            withAnimation(.smooth(duration: 0.9)) {
                position.scrollTo(edge: model.scrollToBottom ? .bottom : .top)
            }
        }
    }

    private func close() {
        PDDetailLayer.close(model: model, reduceMotion: reduceMotion)
    }

    private var topBar: some View {
        ZStack {
            Capsule()
                .fill(armed ? PDTheme.accent : Color.secondary.opacity(0.4))
                .frame(width: armed ? 72 : 40, height: 5)
                .accessibilityHidden(true)
            HStack {
                Button(action: close) {
                    Image(systemName: "xmark")
                        .font(.body.weight(.bold))
                        .foregroundStyle(.primary)
                        .frame(width: 44, height: 44)
                        .glassEffect(.regular.interactive(), in: Circle())
                }
                .buttonStyle(PDPressStyle(depth: 0.85))
                .accessibilityLabel("閉じて一覧へ戻る")
                Spacer()
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, insets.top + 4)
    }

    private var pullDown: PDPan {
        PDPan(direction: .down, allowed: atTop) { translation in
            let y = max(0, translation.height)
            withAnimation(.interactiveSpring) { model.pull = y }
            arm(y > 130)
        } onEnd: { translation, velocity in
            let predicted = translation.height + velocity.height * 0.2
            let dismiss = translation.height > 20 && predicted > 180 && velocity.height > -100
            armed = false
            if dismiss {
                PDDetailLayer.close(model: model, reduceMotion: reduceMotion, velocity: velocity.height)
            } else {
                withAnimation(.spring(duration: 0.4, bounce: 0.3)) { model.pull = 0 }
            }
        }
    }

    private func arm(_ value: Bool) {
        if value == armed { return }
        withAnimation(.spring(duration: 0.3, bounce: 0.5)) { armed = value }
        if value { model.armTick += 1 }
    }

    private var explanation: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("説明").font(.headline).accessibilityAddTraits(.isHeader)
            ForEach(task.paragraphs, id: \.self) { text in
                Text(text).font(.body)
            }
            ForEach(task.bullets, id: \.self) { text in
                Label(text, systemImage: "arrow.turn.down.right").font(.body)
            }
            if task.hasForm {
                Label("授業のあとにフォームから提出", systemImage: "doc.text")
                    .font(.subheadline.weight(.bold))
                    .foregroundStyle(PDTheme.warm)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var facts: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("この授業").font(.headline).accessibilityAddTraits(.isHeader)
            Label(course.name, systemImage: "book.closed")
            Label(course.slot, systemImage: "clock")
            Label(course.room, systemImage: "mappin.and.ellipse")
        }
        .font(.body)
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(PDTheme.background, in: RoundedRectangle(cornerRadius: 24))
    }

    private var muteButton: some View {
        let muted = task.status == .muted
        return Button {
            model.apply(muted ? .pending : .muted, to: task.id, store: store)
        } label: {
            Label(muted ? "ミュートを解除" : "この課題をミュート", systemImage: muted ? "bell.fill" : "bell.slash")
                .font(.body.weight(.bold))
                .contentTransition(.symbolEffect(.replace))
                .frame(maxWidth: .infinity, minHeight: 52)
                .background(PDTheme.background, in: Capsule())
        }
        .buttonStyle(PDPressStyle())
    }

    private var slider: some View {
        PDSlideToDone(done: task.status == .done, model: model) {
            model.apply(task.status == .done ? .pending : .done, to: task.id, store: store)
        }
        .padding(.horizontal, 20)
        .padding(.bottom, insets.bottom + 12)
    }
}

private struct PDDetailHero: View {
    let store: ProtoStore
    let task: ProtoTask

    private var color: Color { PDTheme.urgency(store.urgency(task)) }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(store.course(task.courseID).name)
                .font(.subheadline.weight(.bold))
                .foregroundStyle(PDTheme.course(task.courseID))
            Text(task.title)
                .font(.title.weight(.heavy))
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(store.remainingText(task))
                .font(.system(.largeTitle, design: .rounded).weight(.black).monospacedDigit())
                .foregroundStyle(color)
                .visualEffect { content, proxy in
                    let y = proxy.frame(in: .scrollView).minY
                    let stretch = max(0, min(1, y / 600))
                    return content.scaleEffect(1 + stretch * 0.15, anchor: .leading)
                }
            Label(statusText, systemImage: statusSymbol)
                .font(.subheadline.weight(.bold))
                .contentTransition(.symbolEffect(.replace))
            Text("締切 \(store.date(task.due)) \(store.time(task.due))")
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var statusText: String {
        switch task.status {
        case .pending: return "未提出"
        case .done: return "提出済み"
        case .muted: return "ミュート中"
        }
    }

    private var statusSymbol: String {
        switch task.status {
        case .pending: return "circle.dashed"
        case .done: return "checkmark.circle.fill"
        case .muted: return "bell.slash.fill"
        }
    }
}

/// 開いた後に、下の要素を順に持ち上げる
private struct PDStagger<Content: View>: View {
    let shown: Bool
    let index: Int
    @ViewBuilder let content: Content
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var rise: CGFloat {
        if reduceMotion || shown { return 0 }
        return 40
    }

    var body: some View {
        content
            .offset(y: rise)
            .opacity(shown ? 1 : 0)
            .animation(.spring(duration: 0.45, bounce: 0.2).delay(0.08 + Double(index) * 0.06), value: shown)
    }
}

/// つまみを右端まで引くと提出済み（戻す）。VoiceOver ではただのボタン
private struct PDSlideToDone: View {
    let done: Bool
    let model: PDModel
    let action: () -> Void

    @State private var x: CGFloat = 0
    @State private var armed = false
    @State private var width: CGFloat = 300
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private let knob: CGFloat = 60
    private var travel: CGFloat { max(1, width - knob - 8) }
    private var title: String { done ? "引いて未提出に戻す" : "引いて提出済みにする" }

    var body: some View {
        ZStack(alignment: .leading) {
            track
            label
            thumb
        }
        .frame(height: knob + 8)
        .onGeometryChange(for: CGFloat.self) { proxy in
            proxy.size.width
        } action: { value in
            width = value
        }
        .accessibilityRepresentation {
            Button(done ? "未提出に戻す" : "提出済みにする", action: action)
        }
    }

    private var track: some View {
        ZStack(alignment: .leading) {
            Capsule().fill(PDTheme.background)
            Capsule()
                .fill(PDTheme.good.opacity(0.35))
                .frame(width: max(knob + 8, x + knob + 8))
        }
    }

    private var label: some View {
        Text(title)
            .font(.subheadline.weight(.bold))
            .lineLimit(1)
            .minimumScaleFactor(0.6)
            .frame(maxWidth: .infinity)
            .padding(.leading, knob)
            .padding(.trailing, 12)
            .opacity(1 - Double(x / travel))
    }

    private var thumb: some View {
        Image(systemName: done ? "arrow.uturn.backward" : "chevron.right.2")
            .font(.title3.weight(.heavy))
            .foregroundStyle(PDTheme.onAccent)
            .contentTransition(.symbolEffect(.replace))
            .frame(width: knob, height: knob)
            .background(armed ? PDTheme.good : PDTheme.accent, in: Circle())
            .scaleEffect(armed ? 1.1 : 1)
            .offset(x: x + 4)
            .gesture(drag)
    }

    private var drag: PDPan {
        PDPan(direction: .horizontal) { translation in
            var next = translation.width
            if next < 0 { next = pdRubber(next, limit: 16) }
            if next > travel { next = travel + pdRubber(next - travel, limit: 24) }
            withAnimation(.interactiveSpring) { x = next }
            arm(next > travel * 0.8)
        } onEnd: { _, velocity in
            let predicted = x + velocity.width * 0.15
            let fire = x > travel * 0.3 && predicted > travel * 0.8
            armed = false
            if fire { action() }
            let v = pdRelativeVelocity(velocity.width, distance: -x)
            withAnimation(.interpolatingSpring(duration: 0.45, bounce: 0.3, initialVelocity: v)) { x = 0 }
        }
    }

    private func arm(_ value: Bool) {
        if value == armed { return }
        withAnimation(.spring(duration: 0.25, bounce: 0.6)) { armed = value }
        if value { model.armTick += 1 }
    }
}
#endif
