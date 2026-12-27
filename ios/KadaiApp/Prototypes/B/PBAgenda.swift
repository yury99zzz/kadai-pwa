#if DEBUG
import SwiftUI

enum PBSlotKind {
    case lesson(ProtoLesson)
    case event(ProtoEvent)
    case due(ProtoTask)
    case free(Int)
    case now
}

struct PBSlot: Identifiable {
    let id: String
    let start: String
    let end: String
    let kind: PBSlotKind
}

/// 1 日を時間の順に並べる。空き時間と「いま」も言葉で出す
struct PBAgenda: View {
    let store: ProtoStore
    let model: PBModel
    let zoom: Namespace.ID
    let date: Date

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ScaledMetric(relativeTo: .subheadline) private var column: CGFloat = 52

    init(store: ProtoStore, model: PBModel, zoom: Namespace.ID, date: Date) {
        self.store = store
        self.model = model
        self.zoom = zoom
        self.date = date
    }

    var body: some View {
        let slots = makeSlots()
        let still = reduceMotion
        VStack(alignment: .leading, spacing: 0) {
            ForEach(slots) { slot in
                row(slot)
                    .scrollTransition(.interactive, axis: .vertical) { content, phase in
                        content
                            .opacity(phase.isIdentity ? 1 : 0.2)
                            .offset(x: (phase.isIdentity || still) ? 0 : 14)
                    }
            }
            if slots.isEmpty {
                Text("予定はありません")
                    .font(.title3.weight(.light))
                    .foregroundStyle(PBTheme.ink3)
                    .padding(.vertical, 40)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: - 並び

    private func minutes(_ text: String) -> Int {
        let parts = text.split(separator: ":").compactMap { Int($0) }
        guard parts.count == 2 else { return 0 }
        return parts[0] * 60 + parts[1]
    }

    private func timedSlots() -> [PBSlot] {
        var slots: [PBSlot] = []
        for lesson in store.lessons(on: date) {
            slots.append(PBSlot(id: "l-\(lesson.id)", start: lesson.start, end: lesson.end, kind: .lesson(lesson)))
        }
        for event in store.events(on: date) {
            slots.append(PBSlot(id: "e-\(event.id)", start: event.start ?? "", end: event.end ?? "", kind: .event(event)))
        }
        for task in store.due(on: date) {
            slots.append(PBSlot(id: "d-\(task.id)", start: store.time(task.due), end: "", kind: .due(task)))
        }
        return slots.sorted { minutes($0.start) < minutes($1.start) }
    }

    private func makeSlots() -> [PBSlot] {
        var result: [PBSlot] = []
        var lastEnd = 0
        var nowPlaced = !store.isSameDay(date, store.today)
        let nowText = store.time(store.now)
        for slot in timedSlots() {
            let start = minutes(slot.start)
            if !nowPlaced && start > minutes(nowText) {
                result.append(PBSlot(id: "now", start: nowText, end: "", kind: .now))
                nowPlaced = true
            }
            if lastEnd > 0 && start - lastEnd >= 60 {
                result.append(PBSlot(id: "f-\(slot.id)", start: "", end: "", kind: .free(start - lastEnd)))
            }
            result.append(slot)
            if !slot.end.isEmpty { lastEnd = max(lastEnd, minutes(slot.end)) }
        }
        if !nowPlaced && !result.isEmpty {
            result.append(PBSlot(id: "now", start: nowText, end: "", kind: .now))
        }
        return result
    }

    // MARK: - 行

    @ViewBuilder
    private func row(_ slot: PBSlot) -> some View {
        switch slot.kind {
        case .lesson(let lesson):
            timed(slot) { lessonBody(lesson) }
        case .event(let event):
            timed(slot) { eventBody(event) }
        case .due(let task):
            dueRow(slot, task: task)
        case .free(let length):
            freeRow(length)
        case .now:
            nowRow(slot.start)
        }
    }

    private func timeColumn(_ slot: PBSlot) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(slot.start.isEmpty ? "終日" : slot.start)
                .font(.subheadline.monospacedDigit().weight(.semibold))
                .foregroundStyle(PBTheme.ink)
            if !slot.end.isEmpty {
                Text(slot.end)
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(PBTheme.ink3)
            }
        }
        .frame(minWidth: column, alignment: .leading)
    }

    private func timed<Content: View>(_ slot: PBSlot, @ViewBuilder content: () -> Content) -> some View {
        HStack(alignment: .top, spacing: 14) {
            timeColumn(slot)
            content()
            Spacer(minLength: 0)
        }
        .padding(.vertical, 16)
        .overlay(alignment: .bottom) { PBTheme.hair.frame(height: 0.5) }
        .accessibilityElement(children: .combine)
    }

    private func lessonBody(_ lesson: ProtoLesson) -> some View {
        let course = store.course(lesson.courseID)
        return VStack(alignment: .leading, spacing: 5) {
            Text(course.name)
                .font(.body.weight(.semibold))
                .strikethrough(lesson.cancelled, color: PBTheme.shu)
                .foregroundStyle(lesson.cancelled ? PBTheme.ink3 : PBTheme.ink)
                .fixedSize(horizontal: false, vertical: true)
            Text("\(lesson.period)限")
                .font(.caption)
                .foregroundStyle(PBTheme.ink3)
            if lesson.cancelled {
                flag("休講", symbol: "xmark.circle.fill")
            } else {
                roomLine(lesson, course: course)
            }
            if let note = lesson.note {
                Text(note)
                    .font(.footnote)
                    .foregroundStyle(PBTheme.ink2)
            }
        }
    }

    @ViewBuilder
    private func roomLine(_ lesson: ProtoLesson, course: ProtoCourse) -> some View {
        if lesson.roomChanged {
            flag("教室変更", symbol: "arrow.triangle.swap")
            Text(course.room)
                .font(.footnote)
                .strikethrough()
                .foregroundStyle(PBTheme.ink3)
                .accessibilityLabel("変更前 \(course.room)")
            Text(lesson.room)
                .font(.title3.weight(.bold))
                .foregroundStyle(PBTheme.ink)
                .accessibilityLabel("変更後 \(lesson.room)")
        } else {
            Text(lesson.room)
                .font(.subheadline)
                .foregroundStyle(PBTheme.ink2)
        }
    }

    private func flag(_ text: String, symbol: String) -> some View {
        Label(text, systemImage: symbol)
            .font(.footnote.weight(.bold))
            .foregroundStyle(PBTheme.shu)
    }

    private func eventBody(_ event: ProtoEvent) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(event.title)
                .font(.body.weight(.semibold))
                .foregroundStyle(PBTheme.ink)
            Text(event.place.isEmpty ? event.tag : "\(event.tag)・\(event.place)")
                .font(.caption)
                .foregroundStyle(PBTheme.ai)
        }
    }

    private func dueRow(_ slot: PBSlot, task: ProtoTask) -> some View {
        let source = "cal-\(task.id)"
        let completing = model.completing.contains(task.id)
        return Button {
            model.open(task.id, source: source)
        } label: {
            HStack(alignment: .top, spacing: 14) {
                timeColumn(slot)
                PBGlyph(kind: store.pbGlyph(task, completing: completing), pressure: store.pbPie(task))
                VStack(alignment: .leading, spacing: 3) {
                    Text(task.title)
                        .font(.body)
                        .foregroundStyle(PBTheme.ink)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(task.status == .done ? "締切・提出済み" : "締切・\(store.course(task.courseID).short)")
                        .font(.caption)
                        .foregroundStyle(PBTheme.shu)
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.right")
                    .font(.caption)
                    .foregroundStyle(PBTheme.ink3)
                    .accessibilityHidden(true)
            }
            .padding(.vertical, 16)
            .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle())
        .matchedTransitionSource(id: source, in: zoom) { configuration in
            configuration.clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        }
        .overlay(alignment: .bottom) { PBTheme.hair.frame(height: 0.5) }
    }

    private func freeRow(_ length: Int) -> some View {
        let hours = length / 60
        let rest = length % 60
        let text = rest == 0 ? "空き \(hours)時間" : "空き \(hours)時間\(rest)分"
        return Text(text)
            .font(.caption)
            .foregroundStyle(PBTheme.ink3)
            .padding(.leading, column + 14)
            .padding(.vertical, 14)
    }

    private func nowRow(_ time: String) -> some View {
        HStack(spacing: 8) {
            Text("いま \(time)")
                .font(.caption.weight(.bold).monospacedDigit())
            Rectangle().frame(height: 1.5)
        }
        .foregroundStyle(PBTheme.shu)
        .padding(.vertical, 8)
        .accessibilityElement(children: .combine)
    }
}
#endif
