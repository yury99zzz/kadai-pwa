#if DEBUG
import SwiftUI

/// 課題の 1 ページ。行やカードから広がって開く
struct PBDetailView: View {
    let store: ProtoStore
    let model: PBModel
    let taskID: String

    @State private var position = ScrollPosition(edge: .top)
    @State private var condensed = false
    @State private var drawn = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ScaledMetric(relativeTo: .largeTitle) private var big: CGFloat = 96

    init(store: ProtoStore, model: PBModel, taskID: String) {
        self.store = store
        self.model = model
        self.taskID = taskID
    }

    var body: some View {
        Group {
            if let task = store.task(taskID) {
                page(task)
            } else {
                Text("課題が見つかりません").font(.body)
            }
        }
        .background(PBTheme.paper.ignoresSafeArea())
        .navigationBarTitleDisplayMode(.inline)
    }

    private func page(_ task: ProtoTask) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 30) {
                heading(task)
                countdown(task)
                facts(task)
                bodyText(task)
            }
            .padding(.horizontal, 28)
            .padding(.top, 8)
            .padding(.bottom, 80)
        }
        .scrollPosition($position)
        .scrollBounceBehavior(.always)
        .onScrollGeometryChange(for: Bool.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top > 110
        } action: { _, value in
            withAnimation(.easeOut(duration: 0.22)) { condensed = value }
        }
        .onChange(of: store.command) { _, command in
            scroll(command)
        }
        .toolbar {
            ToolbarItem(placement: .principal) { navTitle(task) }
            ToolbarItem(placement: .topBarTrailing) { muteButton(task) }
        }
        .safeAreaInset(edge: .bottom) { mainAction(task) }
        .onAppear {
            withAnimation(reduceMotion ? nil : .easeOut(duration: 0.9).delay(0.3)) { drawn = true }
        }
    }

    private func scroll(_ command: ProtoCommand?) {
        if case .scroll(let toBottom)? = command?.action {
            withAnimation(.smooth(duration: 1.0)) {
                position.scrollTo(edge: toBottom ? .bottom : .top)
            }
        }
    }

    private func navTitle(_ task: ProtoTask) -> some View {
        VStack(spacing: 1) {
            Text(task.title)
                .font(.footnote.weight(.semibold))
                .lineLimit(1)
            Text(store.remainingText(task))
                .font(.caption2)
                .foregroundStyle(PBTheme.shu)
        }
        .opacity(condensed ? 1 : 0)
        .offset(y: (condensed || reduceMotion) ? 0 : 8)
        .accessibilityHidden(!condensed)
    }

    private func muteButton(_ task: ProtoTask) -> some View {
        let muted = task.status == .muted
        return Button {
            model.toggleMute(task.id, store: store)
        } label: {
            Image(systemName: muted ? "bell.slash.fill" : "bell")
                .contentTransition(.symbolEffect(.replace))
        }
        .accessibilityLabel(muted ? "ミュートを解除" : "ミュート")
    }

    private func heading(_ task: ProtoTask) -> some View {
        let course = store.course(task.courseID)
        return VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 8) {
                PBGlyph(
                    kind: store.pbGlyph(task, completing: model.completing.contains(task.id)),
                    pressure: store.pbPie(task)
                )
                Text(statusWord(task))
                    .font(.footnote.weight(.bold))
                    .foregroundStyle(PBTheme.ink2)
                    .contentTransition(.opacity)
            }
            Text(task.title)
                .font(.title.weight(.bold))
                .foregroundStyle(PBTheme.ink)
                .lineSpacing(4)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(course.name)
                .font(.subheadline)
                .foregroundStyle(PBTheme.ink3)
        }
    }

    private func statusWord(_ task: ProtoTask) -> String {
        switch task.status {
        case .done: return "提出済み"
        case .muted: return "ミュート中"
        case .pending: return store.urgency(task) == .overdue ? "締切超過" : "未提出"
        }
    }

    /// 残り時間の大きな数字と、1 週間のうちどこまで来たかの線
    private func countdown(_ task: ProtoTask) -> some View {
        let remaining = store.remaining(task)
        let urgency = store.urgency(task)
        let hot = urgency == .soon || urgency == .overdue
        let still = reduceMotion
        return VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(remaining.value)
                    .font(.system(size: big, weight: .ultraLight, design: .serif))
                Text(remaining.unit)
                    .font(.title3)
            }
            .foregroundStyle(hot ? PBTheme.shu : PBTheme.ink)
            pressureLine(task, hot: hot)
            Text("締切　\(store.date(task.due)) \(store.time(task.due))")
                .font(.subheadline.monospacedDigit())
                .foregroundStyle(PBTheme.ink2)
        }
        .accessibilityElement(children: .combine)
        .scrollTransition(.interactive, axis: .vertical) { content, phase in
            content
                .opacity(phase.isIdentity ? 1 : 0.1)
                .scaleEffect((phase.isIdentity || still) ? 1 : 0.86, anchor: .leading)
        }
    }

    private func pressureLine(_ task: ProtoTask, hot: Bool) -> some View {
        let amount: CGFloat = drawn ? CGFloat(store.pressure(task)) : 0
        return ZStack(alignment: .leading) {
            PBTheme.hair
            (hot ? PBTheme.shu : PBTheme.ink)
                .scaleEffect(x: amount, y: 1, anchor: .leading)
        }
        .frame(height: 3)
        .clipShape(Capsule())
        .accessibilityHidden(true)
    }

    private func facts(_ task: ProtoTask) -> some View {
        let course = store.course(task.courseID)
        return VStack(spacing: 0) {
            fact("授業", course.slot)
            fact("教室", course.room)
            fact("形式", task.isQuiz ? "小テスト" : (task.hasForm ? "フォーム" : "ファイル提出"))
        }
    }

    private func fact(_ label: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 16) {
            Text(label)
                .font(.footnote)
                .foregroundStyle(PBTheme.ink3)
            Spacer(minLength: 0)
            Text(value)
                .font(.subheadline)
                .foregroundStyle(PBTheme.ink)
                .multilineTextAlignment(.trailing)
        }
        .padding(.vertical, 12)
        .overlay(alignment: .top) { PBTheme.hair.frame(height: 0.5) }
        .accessibilityElement(children: .combine)
    }

    private func bodyText(_ task: ProtoTask) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            ForEach(task.paragraphs, id: \.self) { paragraph in
                Text(paragraph)
                    .font(.body)
                    .lineSpacing(8)
            }
            ForEach(task.bullets, id: \.self) { bullet in
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Text("—").foregroundStyle(PBTheme.shu).accessibilityHidden(true)
                    Text(bullet).lineSpacing(6)
                }
                .font(.body)
            }
            if task.hasForm { formLink }
        }
        .foregroundStyle(PBTheme.ink)
    }

    private var formLink: some View {
        Button {
            model.softTick += 1
        } label: {
            Label("提出フォームを開く", systemImage: "arrow.up.forward")
                .font(.body.weight(.semibold))
                .foregroundStyle(PBTheme.ai)
                .frame(minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle())
    }

    private func mainAction(_ task: ProtoTask) -> some View {
        let done = task.status == .done || model.completing.contains(task.id)
        return Button {
            model.toggleDone(task.id, store: store)
        } label: {
            HStack(spacing: 10) {
                Image(systemName: done ? "arrow.uturn.backward" : "checkmark")
                    .contentTransition(.symbolEffect(.replace))
                Text(done ? "未提出に戻す" : "提出済みにする")
                    .contentTransition(.opacity)
            }
            .font(.headline)
            .foregroundStyle(done ? PBTheme.ink : PBTheme.paper)
            .frame(maxWidth: .infinity, minHeight: 54)
            .background {
                Capsule().fill(done ? PBTheme.card : PBTheme.ink)
            }
            .overlay {
                Capsule().strokeBorder(PBTheme.ink.opacity(done ? 0.25 : 0), lineWidth: 1)
            }
            .contentShape(Capsule())
        }
        .buttonStyle(PBPressStyle(radius: 27))
        .padding(.horizontal, 24)
        .padding(.vertical, 8)
        .background(PBTheme.paper.opacity(0.94))
    }
}
#endif
