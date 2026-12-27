#if DEBUG
import SwiftUI

/// 払える課題カード。右＝完了（戻す）、左＝ミュート（解除）
struct PDCard: View {
    let store: ProtoStore
    let model: PDModel
    let space: Namespace.ID
    let task: ProtoTask

    @State private var offset: CGFloat = 0
    @State private var armed = false
    @State private var flying = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private let threshold: CGFloat = 110

    init(store: ProtoStore, model: PDModel, space: Namespace.ID, task: ProtoTask) {
        self.store = store
        self.model = model
        self.space = space
        self.task = task
    }

    private var rightTarget: ProtoStatus { task.status == .pending ? .done : .pending }
    private var leftTarget: ProtoStatus { task.status == .muted ? .pending : .muted }
    private var opened: Bool { model.openID == task.id && model.origin == "list" }

    var body: some View {
        let still = reduceMotion
        ZStack {
            PDSwipeBack(offset: offset, armed: armed, right: rightTarget, left: leftTarget)
            card
        }
        .scrollTransition(.interactive) { content, phase in
            content
                .scaleEffect(still || phase.isIdentity ? 1 : 0.9)
                .opacity(phase.isIdentity ? 1 : 0.55)
        }
        .onChange(of: model.autoSwipe) { _, id in
            if id == task.id { playSwipe() }
        }
    }

    private var card: some View {
        let tilt = reduceMotion ? 0 : Double(offset / 60)
        return ZStack(alignment: .trailing) {
            Button(action: open) {
                PDCardFace(store: store, task: task)
                    .background(PDTheme.card, in: RoundedRectangle(cornerRadius: 24))
                    .contentShape(RoundedRectangle(cornerRadius: 24))
            }
            .buttonStyle(PDPressStyle(depth: 0.965))
            checkButton
        }
        .matchedGeometryEffect(id: "list-\(task.id)", in: space, isSource: true)
        // 完全に 0 にすると押せなくなり、閉じる途中で掴み直せない
        .opacity(opened ? 0.011 : 1)
        .offset(x: offset)
        .rotationEffect(.degrees(tilt))
        .gesture(swipe)
        .accessibilityAction(named: rightTarget == .done ? "提出済みにする" : "未提出に戻す") {
            model.apply(rightTarget, to: task.id, store: store)
        }
        .accessibilityAction(named: leftTarget == .muted ? "ミュートする" : "ミュートを解除") {
            model.apply(leftTarget, to: task.id, store: store)
        }
    }

    private var checkButton: some View {
        Button {
            playSwipe()
        } label: {
            Image(systemName: task.status == .pending ? "circle" : "arrow.uturn.backward.circle.fill")
                .font(.title)
                .foregroundStyle(PDTheme.accent)
                .frame(width: 56, height: 56)
                .contentShape(Rectangle())
        }
        .buttonStyle(PDPressStyle(depth: 0.75))
        .padding(.trailing, 4)
        .accessibilityLabel(rightTarget == .done ? "提出済みにする" : "未提出に戻す")
    }

    private func open() {
        if abs(offset) > 1 { return }
        model.origin = "list"
        model.openSerial += 1
        if model.openID == task.id {
            // 閉じる途中で掴み直した
            withAnimation(.spring(duration: 0.45, bounce: 0.16)) { model.expanded = true }
        } else {
            model.openID = task.id
        }
    }

    private var swipe: PDPan {
        PDPan(direction: .horizontal, allowed: !flying) { translation in
            follow(translation.width)
        } onEnd: { translation, velocity in
            release(translation.width, velocity: velocity.width)
        }
    }

    private func follow(_ raw: CGFloat) {
        let free = threshold + 30
        var next = raw
        if abs(raw) > free {
            let extra = pdRubber(abs(raw) - free, limit: 120)
            next = raw < 0 ? -(free + extra) : free + extra
        }
        withAnimation(.interactiveSpring) { offset = next }
        arm(abs(raw) > threshold)
    }

    private func arm(_ value: Bool) {
        if value == armed { return }
        withAnimation(.spring(duration: 0.3, bounce: 0.6)) { armed = value }
        if value { model.armTick += 1 }
    }

    /// 距離か速さのどちらかで決まる
    private func release(_ raw: CGFloat, velocity: CGFloat) {
        let predicted = raw + velocity * 0.18
        let sameWay = predicted * raw > 0
        if sameWay && abs(raw) > 24 && (abs(raw) > threshold || abs(predicted) > 220) {
            commit(toRight: raw > 0, velocity: velocity)
        } else {
            armed = false
            let v = pdRelativeVelocity(velocity, distance: -offset)
            withAnimation(.interpolatingSpring(duration: 0.4, bounce: 0.3, initialVelocity: v)) {
                offset = 0
            }
        }
    }

    private func commit(toRight: Bool, velocity: CGFloat) {
        flying = true
        let target: CGFloat = toRight ? 520 : -520
        let status = toRight ? rightTarget : leftTarget
        let v = pdRelativeVelocity(velocity, distance: target - offset)
        let animation = Animation.interpolatingSpring(duration: 0.3, bounce: 0, initialVelocity: v)
        withAnimation(animation, completionCriteria: .logicallyComplete) {
            offset = reduceMotion ? 0 : target
        } completion: {
            model.apply(status, to: task.id, store: store)
            offset = 0
            armed = false
            flying = false
        }
    }

    /// ボタンと自動再生も、払った時と同じ動きを通る
    private func playSwipe() {
        if flying { return }
        if model.autoSwipe == task.id { model.autoSwipe = nil }
        Task { @MainActor in
            withAnimation(.spring(duration: 0.3, bounce: 0.35)) { offset = reduceMotion ? 0 : 130 }
            arm(true)
            try? await Task.sleep(for: .milliseconds(260))
            commit(toRight: true, velocity: 600)
        }
    }
}

/// カードの下から出る行き先の表示。しきい値を越えると弾んで色が付く
private struct PDSwipeBack: View {
    let offset: CGFloat
    let armed: Bool
    let right: ProtoStatus
    let left: ProtoStatus

    private var toRight: Bool { offset > 0 }
    private var status: ProtoStatus { toRight ? right : left }
    private var color: Color { status == .muted ? PDTheme.warm : PDTheme.good }
    private var progress: Double { min(1, Double(abs(offset)) / 110) }

    private var title: String {
        switch status {
        case .done: return "完了"
        case .muted: return "ミュート"
        case .pending: return "戻す"
        }
    }

    private var symbol: String {
        switch status {
        case .done: return "checkmark"
        case .muted: return "bell.slash.fill"
        case .pending: return "arrow.uturn.backward"
        }
    }

    var body: some View {
        RoundedRectangle(cornerRadius: 24)
            .fill(color.opacity(armed ? 1 : 0.18))
            .overlay(alignment: toRight ? .leading : .trailing) { badge }
            .opacity(offset == 0 ? 0 : 1)
            .accessibilityHidden(true)
    }

    private var badge: some View {
        VStack(spacing: 4) {
            Image(systemName: symbol)
                .font(.title2.weight(.heavy))
                .symbolEffect(.bounce, value: armed)
            Text(title).font(.caption.weight(.bold))
        }
        .foregroundStyle(armed ? PDTheme.card : color)
        .scaleEffect(armed ? 1.15 : 0.6 + 0.4 * progress)
        .padding(.horizontal, 22)
    }
}

/// カードの中身。詳細へ広がる時の始まりの顔としても使う
struct PDCardFace: View {
    let store: ProtoStore
    let task: ProtoTask
    @Environment(\.dynamicTypeSize) private var typeSize

    init(store: ProtoStore, task: ProtoTask) {
        self.store = store
        self.task = task
    }

    private var urgencyColor: Color { PDTheme.urgency(store.urgency(task)) }
    private var course: ProtoCourse { store.course(task.courseID) }

    var body: some View {
        layout {
            countdown
            texts
        }
        .padding(14)
        .padding(.trailing, 50)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(alignment: .bottomLeading) { pressureBar }
        .foregroundStyle(.primary)
        .accessibilityElement(children: .combine)
    }

    private var layout: AnyLayout {
        if typeSize.isAccessibilitySize {
            return AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
        }
        return AnyLayout(HStackLayout(alignment: .center, spacing: 14))
    }

    private var countdown: some View {
        VStack(spacing: 0) {
            Text(store.remaining(task).value)
                .font(.system(.title, design: .rounded).weight(.black).monospacedDigit())
            Text(store.remaining(task).unit)
                .font(.caption2.weight(.bold))
                .multilineTextAlignment(.center)
        }
        .foregroundStyle(urgencyColor)
        .frame(minWidth: 62)
    }

    private var texts: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                Circle().fill(PDTheme.course(task.courseID)).frame(width: 8, height: 8)
                Text(course.short).font(.caption.weight(.bold))
                if task.isQuiz {
                    Label("小テスト", systemImage: "timer").font(.caption)
                }
            }
            Text(task.title)
                .font(.body.weight(.semibold))
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            Text(dueText)
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var dueText: String {
        guard let due = task.due else { return "締切なし" }
        return "\(store.relativeDay(due)) \(store.time(due)) まで"
    }

    /// 締切が近いほど長くなる
    private var pressureBar: some View {
        Capsule()
            .fill(urgencyColor)
            .frame(height: 4)
            .scaleEffect(x: store.pressure(task), anchor: .leading)
            .padding(.horizontal, 22)
            .padding(.bottom, 4)
            .accessibilityHidden(true)
    }
}
#endif
