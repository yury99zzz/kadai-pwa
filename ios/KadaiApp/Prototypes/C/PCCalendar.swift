#if DEBUG
import SwiftUI

/// カレンダー：日付の上を透明な雫（レンズ）が指に付いて動く。週は月へ連続して伸びる。
struct PCCalendarScreen: View {
    let store: ProtoStore
    let dayOffset: Int
    let monthMode: Bool
    let zoom: Namespace.ID
    @Binding var position: ScrollPosition
    let onSelect: (Int) -> Void
    let onMonth: () -> Void
    let onOpen: (String) -> Void

    @State var scrolled = false
    @Namespace var glass
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var selected: Date { store.day(dayOffset) }
    private var accent: Color { PCTone.calendar.accent(scheme) }
    private var drift: Double {
        reduceMotion ? 0 : Double(((dayOffset % 7) + 7) % 7) / 6 - 0.5
    }

    var body: some View {
        ZStack {
            PCBackground(tone: .calendar, drift: drift)
            VStack(spacing: 0) {
                header
                PCDatePicker(
                    store: store,
                    selected: selected,
                    showsMonth: monthMode && !scrolled,
                    onSelect: onSelect
                )
                .padding(.horizontal, 12)
                agenda
            }
        }
    }

    // MARK: - 見出しと前後の雫

    private var header: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(store.month(selected))
                .font(scrolled ? .headline : .largeTitle.weight(.heavy))
                .contentTransition(.numericText())
                .accessibilityAddTraits(.isHeader)
                .padding(.trailing, 44)
            controls
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 16)
        .padding(.top, 8)
        .padding(.bottom, 8)
    }

    private var controls: some View {
        GlassEffectContainer(spacing: 10) {
            HStack(spacing: 10) {
                stepper
                monthButton
                Spacer(minLength: 0)
                if dayOffset != 0 { todayButton }
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
    }

    /// 2 つのガラスを 1 つのかたまりに見せる
    private var stepper: some View {
        HStack(spacing: 0) {
            arrow("chevron.left", label: monthMode ? "前の月" : "前の週", direction: -1)
            arrow("chevron.right", label: monthMode ? "次の月" : "次の週", direction: 1)
        }
    }

    private func arrow(_ symbol: String, label: String, direction: Int) -> some View {
        Button {
            onSelect(step(direction))
        } label: {
            Image(systemName: symbol)
                .font(.body.weight(.bold))
                .frame(width: 48, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PCPressStyle())
        .glassEffect(.regular.interactive(), in: Capsule())
        .glassEffectUnion(id: "steps", namespace: glass)
        .accessibilityLabel(label)
    }

    private func step(_ direction: Int) -> Int {
        let component: Calendar.Component = monthMode ? .month : .weekOfYear
        let target = ProtoStore.calendar.date(byAdding: component, value: direction, to: selected) ?? selected
        return ProtoStore.calendar.dateComponents([.day], from: store.today, to: target).day ?? dayOffset
    }

    private var monthButton: some View {
        Button(action: onMonth) {
            Label(monthMode ? "週で見る" : "月で見る", systemImage: monthMode ? "chevron.up" : "chevron.down")
                .font(.subheadline.weight(.bold))
                .padding(.horizontal, 16)
                .frame(height: 44)
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: Capsule())
        .glassEffectID("month", in: glass)
    }

    private var todayButton: some View {
        Button {
            onSelect(0)
        } label: {
            Label("今日", systemImage: "arrow.uturn.backward")
                .font(.subheadline.weight(.bold))
                .padding(.horizontal, 16)
                .frame(height: 44)
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.tint(accent.opacity(0.35)).interactive(), in: Capsule())
        .glassEffectID("today", in: glass)
        .glassEffectTransition(reduceMotion ? .materialize : .matchedGeometry)
    }

    // MARK: - その日の流れ

    private var dayTransition: AnyTransition {
        if reduceMotion { return AnyTransition.opacity }
        return AnyTransition(BlurReplaceTransition(configuration: .downUp))
    }

    private var agenda: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                dayContent
                    .id(dayOffset)
                    .transition(dayTransition)
                weekDeadlines
            }
            .padding(.horizontal, 16)
            .padding(.top, 8)
            .padding(.bottom, 160)
        }
        .scrollPosition($position)
        .onScrollGeometryChange(for: CGFloat.self) { geometry in
            let y = geometry.contentOffset.y + geometry.contentInsets.top
            if y > 60 { return 1 }
            if y < 4 { return 0 }
            return 0.5
        } action: { _, value in
            if value == 0.5 { return }
            withAnimation(.spring(duration: 0.45, bounce: 0.2)) { scrolled = value == 1 }
        }
    }

    private var dayContent: some View {
        let lessons = store.lessons(on: selected)
        let events = store.events(on: selected)
        let due = store.due(on: selected)
        return VStack(alignment: .leading, spacing: 10) {
            Text("\(store.relativeDay(selected))の流れ")
                .font(.title3.weight(.heavy))
                .accessibilityAddTraits(.isHeader)
            if let holiday = store.holiday(on: selected) {
                note("\(holiday)（祝日）・授業はありません", symbol: "flag.fill")
            }
            ForEach(lessons) { lesson in
                lessonRow(lesson)
            }
            ForEach(events) { event in
                eventRow(event)
            }
            ForEach(due) { task in
                dueRow(task)
            }
            if lessons.isEmpty && events.isEmpty && due.isEmpty {
                note("予定はありません", symbol: "drop")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func note(_ text: String, symbol: String) -> some View {
        Label(text, systemImage: symbol)
            .font(.body)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(18)
            .pcSlab(22)
    }

    private func lessonRow(_ lesson: ProtoLesson) -> some View {
        PCLessonRow(course: store.course(lesson.courseID), lesson: lesson)
    }

    private func eventRow(_ event: ProtoEvent) -> some View {
        HStack(alignment: .top, spacing: 14) {
            Image(systemName: "diamond.fill")
                .foregroundStyle(accent)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                Text(event.title).font(.body.weight(.semibold))
                Text(eventMeta(event))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
        }
        .padding(18)
        .pcSlab(22)
        .accessibilityElement(children: .combine)
    }

    private func eventMeta(_ event: ProtoEvent) -> String {
        var parts: [String] = [event.tag]
        if let start = event.start, let end = event.end {
            parts.append("\(start)〜\(end)")
        } else {
            parts.append("終日")
        }
        if !event.place.isEmpty { parts.append(event.place) }
        return parts.joined(separator: "・")
    }

    private func dueRow(_ task: ProtoTask) -> some View {
        Button {
            onOpen(task.id)
        } label: {
            dueLabel(task)
        }
        .buttonStyle(PCPressStyle())
        .matchedTransitionSource(id: task.id, in: zoom) { source in
            source.clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
        }
    }

    private func dueLabel(_ task: ProtoTask) -> some View {
        HStack(spacing: 14) {
            VStack(alignment: .leading, spacing: 4) {
                PCUrgencyTag(task: task, store: store)
                Text(task.title)
                    .font(.body.weight(.semibold))
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                Text("\(store.date(task.due)) \(store.time(task.due)) 締切")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            Image(systemName: "chevron.right")
                .foregroundStyle(.secondary)
                .accessibilityHidden(true)
        }
        .padding(18)
        .pcSlab(22)
    }

    // MARK: - この週の締切

    private var otherDeadlines: [ProtoTask] {
        store.week(containing: selected)
            .filter { !store.isSameDay($0, selected) }
            .flatMap { store.due(on: $0) }
    }

    @ViewBuilder
    private var weekDeadlines: some View {
        let items = otherDeadlines
        if !items.isEmpty {
            Text("同じ週のほかの締切")
                .font(.headline)
                .padding(.top, 20)
                .accessibilityAddTraits(.isHeader)
            ForEach(items) { task in
                dueRow(task)
            }
        }
    }
}

struct PCLessonRow: View {
    let course: ProtoCourse
    let lesson: ProtoLesson
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            time
            detail
            Spacer(minLength: 0)
        }
        .padding(18)
        .pcSlab(22)
        .accessibilityElement(children: .combine)
    }

    private var time: some View {
        VStack(spacing: 2) {
            Text("\(lesson.period)限").font(.headline)
            Text(lesson.start).font(.caption).monospacedDigit()
            Text(lesson.end).font(.caption).monospacedDigit().foregroundStyle(.secondary)
        }
        .frame(minWidth: 46)
    }

    private var detail: some View {
        VStack(alignment: .leading, spacing: 5) {
            if lesson.cancelled {
                badge("休講", symbol: "xmark.octagon.fill", tone: .urgent)
            }
            if lesson.roomChanged {
                badge("教室変更", symbol: "arrow.triangle.swap", tone: .near)
            }
            Text(course.short)
                .font(.body.weight(.semibold))
                .strikethrough(lesson.cancelled)
                .foregroundStyle(lesson.cancelled ? Color.secondary : Color.primary)
            if !lesson.room.isEmpty {
                Label(lesson.room, systemImage: "mappin")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            if let note = lesson.note {
                Text(note)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func badge(_ text: String, symbol: String, tone: PCTone) -> some View {
        Label(text, systemImage: symbol)
            .font(.footnote.weight(.heavy))
            .foregroundStyle(tone.accent(scheme))
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(tone.accent(scheme).opacity(0.14), in: Capsule())
    }
}
#endif
