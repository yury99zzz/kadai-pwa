#if DEBUG
import SwiftUI

/// 時刻の列・線と駅の印・中身の 1 行
struct PERow<Content: View>: View {
    @ScaledMetric(relativeTo: .footnote) var timeWidth: CGFloat = 46
    @Environment(\.dynamicTypeSize) var typeSize

    let time: String
    let symbol: String
    let color: Color
    var dashed = false
    @ViewBuilder let content: Content

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            if !typeSize.isAccessibilitySize {
                Text(time)
                    .font(.footnote.weight(.semibold).monospacedDigit())
                    .foregroundStyle(PEColor.sub)
                    .frame(width: timeWidth, alignment: .trailing)
                    .padding(.top, 4)
            }
            node
            VStack(alignment: .leading, spacing: 4) {
                if typeSize.isAccessibilitySize && !time.isEmpty {
                    Text(time).font(.footnote.weight(.semibold))
                }
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.bottom, 14)
        }
        .background(alignment: .topLeading) { rail }
    }

    private var node: some View {
        Image(systemName: symbol)
            .font(.system(size: 13, weight: .heavy))
            .foregroundStyle(color)
            .frame(width: 26, height: 26)
            .background(PEColor.ground, in: Circle())
            .overlay(Circle().strokeBorder(color, lineWidth: 2))
            .accessibilityHidden(true)
    }

    private var rail: some View {
        let style = StrokeStyle(lineWidth: 4, dash: dashed ? [3, 6] : [])
        let x: CGFloat = typeSize.isAccessibilitySize ? 11 : timeWidth + 19
        return PEVerticalLine()
            .stroke(PEColor.rail, style: style)
            .frame(width: 4)
            .padding(.leading, x)
            .accessibilityHidden(true)
    }
}

/// 駅ごとの表示の出し分け
struct PEStopView: View {
    let model: PEModel
    let stop: PEStop
    let prefix: String
    let space: Namespace.ID

    var body: some View {
        switch stop.kind {
        case .now: nowRow
        case .gap(let seconds): gapRow(seconds)
        case .lesson(let lesson): PELessonRow(model: model, lesson: lesson, stop: stop)
        case .event(let event): PEEventRow(model: model, event: event, stop: stop)
        case .deadline(let task): PEDeadlineRow(model: model, task: task, prefix: prefix, space: space)
        }
    }

    private var nowRow: some View {
        PERow(time: model.store.time(model.store.now), symbol: "figure.walk", color: PEColor.free) {
            Text("いま、ここ")
                .font(.headline)
                .foregroundStyle(PEColor.free)
                .padding(.top, 2)
        }
    }

    private func gapRow(_ seconds: TimeInterval) -> some View {
        PERow(time: "", symbol: "hourglass", color: PEColor.free, dashed: true) {
            Text("空き " + model.durationText(seconds))
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(PEColor.free)
                .padding(.vertical, 4)
        }
    }
}

struct PELessonRow: View {
    let model: PEModel
    let lesson: ProtoLesson
    let stop: PEStop

    private var course: ProtoCourse { model.store.course(lesson.courseID) }
    private var finished: Bool { (stop.end ?? .distantFuture) < model.store.now }
    private var symbol: String { lesson.cancelled ? "xmark" : "mappin" }
    private var color: Color { lesson.cancelled ? PEColor.alert : PEColor.line(lesson.courseID) }

    var body: some View {
        PERow(time: lesson.start, symbol: symbol, color: color) {
            VStack(alignment: .leading, spacing: 4) {
                signs
                if !lesson.cancelled && !lesson.room.isEmpty {
                    Text(lesson.room)
                        .font(.title3.weight(.heavy))
                        .foregroundStyle(PEColor.ink)
                }
                Text("\(lesson.period)限 " + course.name)
                    .font(.subheadline.weight(.medium))
                    .strikethrough(lesson.cancelled)
                    .foregroundStyle(lesson.cancelled ? PEColor.sub : PEColor.ink)
                Text(detail)
                    .font(.caption)
                    .foregroundStyle(PEColor.sub)
            }
            .opacity(finished ? 0.55 : 1)
        }
        .accessibilityElement(children: .combine)
    }

    private var detail: String {
        var text = lesson.start + "–" + lesson.end
        if let note = lesson.note { text += "　" + note }
        if finished { text += "　終了" }
        return text
    }

    @ViewBuilder
    private var signs: some View {
        if lesson.cancelled {
            PESign(text: "休講", symbol: "xmark.octagon.fill", color: PEColor.alert)
        }
        if lesson.roomChanged {
            PESign(text: "教室変更", symbol: "arrow.triangle.swap", color: PEColor.alert)
        }
    }
}

struct PEEventRow: View {
    let model: PEModel
    let event: ProtoEvent
    let stop: PEStop

    var body: some View {
        PERow(time: event.start ?? "終日", symbol: "person.2.fill", color: PEColor.sub) {
            VStack(alignment: .leading, spacing: 2) {
                Text(event.title)
                    .font(.body.weight(.semibold))
                    .foregroundStyle(PEColor.ink)
                Text(detail)
                    .font(.caption)
                    .foregroundStyle(PEColor.sub)
            }
            .padding(.top, 3)
        }
        .accessibilityElement(children: .combine)
    }

    private var detail: String {
        var parts = [event.tag]
        if let end = event.end { parts.append(end + "まで") }
        if !event.place.isEmpty { parts.append(event.place) }
        return parts.joined(separator: "・")
    }
}

/// 締切の駅。近いほど大きく、押すとこのまま詳細に広がる
struct PEDeadlineRow: View {
    let model: PEModel
    let task: ProtoTask
    let prefix: String
    let space: Namespace.ID

    private var key: String { prefix + "-" + task.id }
    private var urgency: ProtoUrgency { model.store.urgency(task) }
    private var hot: Bool { task.status == .pending && (urgency == .soon || urgency == .overdue) }
    private var stamped: Bool { task.status == .done || model.stamping.contains(task.id) }
    private var accent: Color { hot ? PEColor.alert : PEColor.line(task.courseID) }

    var body: some View {
        let time = task.due == nil ? "" : model.store.time(task.due)
        let symbol = stamped ? "checkmark" : "flag.fill"
        PERow(time: time, symbol: symbol, color: stamped ? PEColor.free : accent) {
            slot
        }
    }

    @ViewBuilder
    private var slot: some View {
        if model.openKey == key {
            card.hidden()
        } else {
            card
        }
    }

    private var card: some View {
        HStack(alignment: .top, spacing: 4) {
            Button {
                model.open(task.id, key: key)
            } label: {
                summary
            }
            .buttonStyle(PEPressStyle())
            .accessibilityHint("詳細を開きます")
            checkButton
        }
        .padding(.leading, 14)
        .padding(.vertical, hot ? 14 : 10)
        .padding(.trailing, 4)
        .background { cardBackground }
        .contextMenu {
            Button {
                model.toggleMute(task.id)
            } label: {
                Label(task.status == .muted ? "ミュートを外す" : "ミュート", systemImage: "bell.slash")
            }
        }
    }

    private var cardBackground: some View {
        RoundedRectangle(cornerRadius: 18, style: .continuous)
            .fill(PEColor.surface)
            .overlay {
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .strokeBorder(accent, lineWidth: hot ? 3 : 1)
            }
            .modifier(PEMatched(id: key, space: space, enabled: !model.reduceMotion))
    }

    private var summary: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                PELineName(course: model.store.course(task.courseID))
                Text(task.isQuiz ? "小テストの締切" : "締切")
                    .font(.caption.weight(.bold))
                    .foregroundStyle(PEColor.sub)
            }
            if hot { bigRemaining }
            Text(task.title)
                .font(hot ? .headline : .subheadline.weight(.semibold))
                .foregroundStyle(PEColor.ink)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            footnote
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .overlay(alignment: .trailing) {
            if stamped { PEStamp() }
        }
    }

    private var bigRemaining: some View {
        Text(model.store.remainingText(task))
            .font(.system(.largeTitle, design: .rounded).weight(.heavy).monospacedDigit())
            .foregroundStyle(PEColor.alert)
    }

    @ViewBuilder
    private var footnote: some View {
        if task.status == .pending, let due = task.due, due > model.store.now {
            let free = model.durationText(model.freeSeconds(until: due))
            let lead = hot ? "手が空くのは " : model.store.remainingText(task) + "・空き "
            Text(lead + free)
                .font(.caption.weight(.bold))
                .foregroundStyle(PEColor.free)
        } else {
            Text(model.store.date(task.due) + (task.due == nil ? "" : "　" + model.store.remainingText(task)))
                .font(.caption)
                .foregroundStyle(PEColor.sub)
        }
    }

    private var checkButton: some View {
        Button {
            model.toggleDone(task.id)
        } label: {
            Image(systemName: stamped ? "checkmark.circle.fill" : "circle")
                .font(.title2)
                .foregroundStyle(stamped ? PEColor.free : PEColor.sub)
                .contentTransition(.symbolEffect(.replace))
                .frame(width: 48, height: 48)
                .contentShape(Rectangle())
        }
        .buttonStyle(PEPressStyle())
        .accessibilityLabel(stamped ? "未提出に戻す、" + task.title : "提出済みにする、" + task.title)
    }
}

/// 改札の判子
struct PEStamp: View {
    @State var hit = false
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    var body: some View {
        stamp
            .keyframeAnimator(initialValue: 1.0, trigger: hit) { view, scale in
                view.scaleEffect(scale)
            } keyframes: { _ in
                KeyframeTrack(\.self) {
                    MoveKeyframe(2.4)
                    SpringKeyframe(1.0, duration: 0.45, spring: .bouncy)
                }
            }
            .onAppear {
                if !reduceMotion { hit = true }
            }
            .allowsHitTesting(false)
    }

    private var stamp: some View {
        Text("済")
            .font(.title2.weight(.black))
            .foregroundStyle(PEColor.free)
            .padding(10)
            .background(PEColor.surface.opacity(0.9), in: Circle())
            .overlay(Circle().strokeBorder(PEColor.free, lineWidth: 3))
            .rotationEffect(.degrees(-12))
            .accessibilityHidden(true)
    }
}
#endif
