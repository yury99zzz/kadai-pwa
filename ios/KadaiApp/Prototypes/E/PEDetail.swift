#if DEBUG
import SwiftUI

/// 詳細：締切の駅が画面いっぱいに広がり、「締切までの道のり」を見せる
struct PEDetailView: View {
    let model: PEModel
    let task: ProtoTask
    let key: String
    let space: Namespace.ID

    @GestureState(resetTransaction: Transaction(animation: .spring(duration: 0.4, bounce: 0.25)))
    var drag: CGSize = .zero
    @State var scrolled = false
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    private var course: ProtoCourse { model.store.course(task.courseID) }

    var body: some View {
        let pulled: CGFloat = max(drag.height, 0)
        let shrink: CGFloat = reduceMotion ? 1 : 1 - min(pulled / 2400, 0.1)
        ZStack {
            RoundedRectangle(cornerRadius: 28, style: .continuous)
                .fill(PEColor.ground)
                .modifier(PEMatched(id: key, space: space, enabled: !reduceMotion))
                .ignoresSafeArea()
            VStack(spacing: 0) {
                topBar
                scroll
            }
        }
        .safeAreaInset(edge: .bottom) { actions }
        .scaleEffect(shrink)
        .offset(y: reduceMotion ? 0 : pulled)
        .accessibilityAddTraits(.isModal)
        .accessibilityAction(.escape) { model.close() }
    }

    private var topBar: some View {
        HStack(spacing: 10) {
            Button {
                model.close()
            } label: {
                Image(systemName: "chevron.down")
                    .font(.headline)
                    .frame(width: 44, height: 44)
                    .glassEffect(.regular.interactive(), in: Circle())
            }
            .buttonStyle(PEPressStyle())
            .accessibilityLabel("閉じる")
            if scrolled {
                Text(model.store.remainingText(task) + "　" + task.title)
                    .font(.subheadline.weight(.bold))
                    .lineLimit(1)
                    .transition(.opacity)
            }
            Spacer(minLength: 48)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 6)
        .contentShape(Rectangle())
        .gesture(dismissDrag)
    }

    private var dismissDrag: some Gesture {
        DragGesture(minimumDistance: 8, coordinateSpace: .global)
            .updating($drag) { value, state, _ in state = value.translation }
            .onEnded { value in
                if value.predictedEndTranslation.height > 180 { model.close() }
            }
    }

    private var scroll: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    title.id("top")
                    PEJourney(model: model, task: task)
                    description
                    Color.clear.frame(height: 8).id("bottom")
                }
                .padding(.horizontal, 20)
            }
            .onScrollGeometryChange(for: Bool.self) { geo in
                geo.contentOffset.y + geo.contentInsets.top > 90
            } action: { _, value in
                withAnimation(model.motion) { scrolled = value }
            }
            .onChange(of: model.detailScroll) { _, request in
                guard let request else { return }
                withAnimation(model.motion) {
                    proxy.scrollTo(request.target, anchor: request.target == "bottom" ? .bottom : .top)
                }
            }
        }
    }

    private var title: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                PELineName(course: course)
                Text(course.name).font(.caption).foregroundStyle(PEColor.sub)
            }
            Text(task.title)
                .font(.title2.weight(.heavy))
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(model.store.remainingText(task))
                .font(.system(.largeTitle, design: .rounded).weight(.black).monospacedDigit())
                .foregroundStyle(remainingColor)
            Text(dueText).font(.headline)
            statusSign
        }
        .padding(.top, 8)
    }

    private var remainingColor: Color {
        switch model.store.urgency(task) {
        case .overdue, .soon: return PEColor.alert
        default: return PEColor.ink
        }
    }

    private var dueText: String {
        if task.due == nil { return "締切はありません" }
        return "締切　" + model.store.date(task.due) + " " + model.store.time(task.due)
    }

    @ViewBuilder
    private var statusSign: some View {
        if task.status == .done {
            PESign(text: "提出済み", symbol: "checkmark.seal.fill", color: PEColor.free)
        } else if task.status == .muted {
            PESign(text: "ミュート中", symbol: "bell.slash.fill", color: PEColor.sub)
        }
    }

    private var description: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("やること")
                .font(.title3.weight(.heavy))
                .accessibilityAddTraits(.isHeader)
            ForEach(task.paragraphs, id: \.self) { text in
                Text(text).font(.body).lineSpacing(5)
            }
            ForEach(task.bullets, id: \.self) { text in
                Label(text, systemImage: "smallcircle.filled.circle")
                    .font(.body)
            }
            if task.hasForm {
                Label("提出はフォームから", systemImage: "list.bullet.rectangle")
                    .font(.subheadline.weight(.bold))
            }
            if task.isQuiz {
                Label("小テストです", systemImage: "timer")
                    .font(.subheadline.weight(.bold))
            }
        }
    }

    private var actions: some View {
        VStack(spacing: 8) {
            PESlide(done: task.status == .done || model.stamping.contains(task.id)) {
                model.toggleDone(task.id)
            }
            HStack(spacing: 8) {
                secondary(task.status == .done ? "押して戻す" : "押して提出済みに", symbol: "hand.tap") {
                    model.toggleDone(task.id)
                }
                secondary(task.status == .muted ? "ミュートを外す" : "ミュート", symbol: "bell.slash") {
                    model.toggleMute(task.id)
                }
            }
        }
        .padding(12)
        .glassEffect(.regular, in: RoundedRectangle(cornerRadius: 32, style: .continuous))
        .padding(.horizontal, 12)
    }

    private func secondary(_ text: String, symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(text, systemImage: symbol)
                .font(.subheadline.weight(.bold))
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .frame(maxWidth: .infinity, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PEPressStyle())
    }
}

/// いまから締切まで、日ごとの「手が空く帯」
struct PEJourney: View {
    let model: PEModel
    let task: ProtoTask

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let due = task.due, due <= model.store.now {
                Label("締切を過ぎています", systemImage: "exclamationmark.triangle.fill")
                    .font(.headline)
                    .foregroundStyle(PEColor.alert)
            } else {
                summary
                ForEach(0...lastDay, id: \.self) { day in
                    dayBar(day)
                }
                Text("帯は 7〜24 時。濃い所が空き時間。授業と予定は除いています。")
                    .font(.caption)
                    .foregroundStyle(PEColor.sub)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(PEColor.surface, in: RoundedRectangle(cornerRadius: 22, style: .continuous))
    }

    private var until: Date { task.due ?? model.store.day(1) }
    private var lastDay: Int { min(max(model.dayIndex(until), 0), 6) }

    private var summary: some View {
        let free = model.durationText(model.freeSeconds(until: until))
        let lead = task.due == nil ? "今日このあと空くのは" : "締切までに手が空くのは"
        return VStack(alignment: .leading, spacing: 2) {
            Text(lead).font(.subheadline.weight(.bold))
            Text(free)
                .font(.system(.title, design: .rounded).weight(.black).monospacedDigit())
                .foregroundStyle(PEColor.free)
        }
        .accessibilityElement(children: .combine)
    }

    private func dayBar(_ day: Int) -> some View {
        let store = model.store
        let name = store.relativeDay(store.day(day))
        let spans = model.freeSpans(day: day, from: store.now, to: until)
        let free = model.durationText(model.freeSeconds(day: day, until: until))
        return VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(name).font(.caption.weight(.bold))
                Spacer()
                Text(free).font(.caption.weight(.semibold)).foregroundStyle(PEColor.free)
            }
            PEBar(dayStart: store.day(day), spans: spans, due: day == model.dayIndex(until) ? task.due : nil)
                .frame(height: 18)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(name + "、空き " + free)
    }
}

struct PEBar: View {
    let dayStart: Date
    let spans: [PESpan]
    let due: Date?

    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .leading) {
                Capsule().fill(PEColor.rail.opacity(0.4))
                ForEach(spans.indices, id: \.self) { i in
                    block(spans[i], width: geo.size.width)
                }
                if let due {
                    Image(systemName: "flag.fill")
                        .font(.system(size: 13, weight: .black))
                        .foregroundStyle(PEColor.alert)
                        .offset(x: min(position(due, width: geo.size.width), geo.size.width - 12), y: -4)
                }
            }
        }
    }

    private func position(_ date: Date, width: CGFloat) -> CGFloat {
        let hours = date.timeIntervalSince(dayStart) / 3600
        let ratio = min(max((hours - 7) / 17, 0), 1)
        return width * CGFloat(ratio)
    }

    private func block(_ span: PESpan, width: CGFloat) -> some View {
        let x = position(span.start, width: width)
        let w = max(position(span.end, width: width) - x, 2)
        return RoundedRectangle(cornerRadius: 4)
            .fill(PEColor.free)
            .frame(width: w)
            .offset(x: x)
    }
}

/// 改札を抜けるように、右へ引いて提出済みにする
struct PESlide: View {
    let done: Bool
    let action: () -> Void

    @GestureState(resetTransaction: Transaction(animation: .spring(duration: 0.35, bounce: 0.3)))
    var drag: CGFloat = 0
    @ScaledMetric(relativeTo: .body) var height: CGFloat = 56

    var body: some View {
        GeometryReader { geo in
            let knob = height - 8
            let travel = max(geo.size.width - height, 1)
            let x = min(max(drag, 0), travel)
            ZStack(alignment: .leading) {
                Capsule().fill(PEColor.ink.opacity(0.1))
                Capsule()
                    .fill(PEColor.free.opacity(0.35))
                    .frame(width: x + height)
                Text(done ? "右へ引いて未提出に戻す" : "右へ引いて提出済みに")
                    .font(.subheadline.weight(.heavy))
                    .lineLimit(1)
                    .minimumScaleFactor(0.6)
                    .padding(.leading, height)
                    .padding(.trailing, 12)
                    .frame(maxWidth: .infinity)
                Image(systemName: done ? "arrow.uturn.backward" : "chevron.right.2")
                    .font(.headline.weight(.black))
                    .contentTransition(.symbolEffect(.replace))
                    .foregroundStyle(PEColor.onStrong)
                    .frame(width: knob, height: knob)
                    .background(PEColor.free, in: Circle())
                    .offset(x: 4 + x)
                    .gesture(
                        DragGesture(coordinateSpace: .global)
                            .updating($drag) { value, state, _ in state = value.translation.width }
                            .onEnded { value in
                                if value.translation.width > travel * 0.75 { action() }
                            }
                    )
            }
        }
        .frame(height: height)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(done ? "未提出に戻す" : "提出済みにする")
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { action() }
    }
}
#endif
