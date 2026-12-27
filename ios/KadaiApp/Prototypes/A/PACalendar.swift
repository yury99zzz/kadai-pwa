#if DEBUG
import SwiftUI

struct PACalendarScreen: View {
    let model: PAModel
    @Namespace var zoomSpace
    @Environment(\.accessibilityReduceMotion) var reduceMotion
    @State var position = ScrollPosition(edge: .top)
    @GestureState(resetTransaction: Transaction(animation: .snappy)) var swipe: CGFloat = 0

    private var store: ProtoStore { model.store }
    private var date: Date { store.day(model.dayOffset) }

    var body: some View {
        @Bindable var model = model
        NavigationStack(path: $model.calendarPath) {
            VStack(spacing: 0) {
                PAMonthStrip(model: model)
                agendaScroll
            }
            .background(Color(uiColor: .systemGroupedBackground))
            .navigationTitle(monthTitle)
            .navigationSubtitle(yearTitle)
            .toolbar { paToolbar }
            .navigationDestination(for: String.self) { id in
                PADetailScreen(model: model, taskID: id, showsClose: false)
                    .modifier(PAZoom(id: id, namespace: zoomSpace))
            }
        }
    }

    private var monthTitle: String {
        "\(ProtoStore.calendar.component(.month, from: date))月"
    }

    private var yearTitle: String {
        "\(ProtoStore.calendar.component(.year, from: date))年"
    }

    @ToolbarContentBuilder
    private var paToolbar: some ToolbarContent {
        ToolbarItemGroup(placement: .topBarTrailing) {
            Button(model.monthExpanded ? "前の月" : "前の週", systemImage: "chevron.left") { step(-1) }
            Button(model.monthExpanded ? "次の月" : "次の週", systemImage: "chevron.right") { step(1) }
        }
        ToolbarSpacer(.fixed, placement: .topBarTrailing)
        ToolbarItem(placement: .topBarTrailing) {
            Button("今日") { model.select(day: 0) }
        }
    }

    private func step(_ direction: Int) {
        let component: Calendar.Component = model.monthExpanded ? .month : .weekOfYear
        guard let target = ProtoStore.calendar.date(byAdding: component, value: direction, to: date) else { return }
        let days = ProtoStore.calendar.dateComponents([.day], from: store.today, to: target).day ?? 0
        model.select(day: days)
    }

    private var agendaScroll: some View {
        ScrollView {
            PAAgenda(model: model, date: date, namespace: zoomSpace)
                .id(model.dayOffset)
                .transition(dayTransition)
                .offset(x: reduceMotion ? 0 : swipe)
                .padding(16)
                .frame(maxWidth: .infinity, minHeight: 420, alignment: .top)
                .contentShape(Rectangle())
                .simultaneousGesture(daySwipe)
        }
        .scrollPosition($position)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .onScrollGeometryChange(for: Bool.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top > 40
        } action: { _, scrolled in
            if scrolled && model.monthExpanded { model.setMonth(expanded: false) }
        }
        .safeAreaInset(edge: .bottom) { PAUndoToast(model: model) }
        .modifier(PAAutoScroll(store: store, isActive: isFront, position: $position))
    }

    private var isFront: Bool {
        model.tab == .calendar && model.calendarPath.isEmpty && model.sheet == nil
    }

    private var dayTransition: AnyTransition {
        if reduceMotion { return .opacity }
        let edge: Edge = model.movedForward ? .trailing : .leading
        return .asymmetric(insertion: .move(edge: edge).combined(with: .opacity), removal: .opacity)
    }

    private var daySwipe: some Gesture {
        DragGesture(minimumDistance: 30)
            .updating($swipe) { value, state, _ in
                let t = value.translation
                if abs(t.width) > abs(t.height) * 1.5 { state = t.width * 0.5 }
            }
            .onEnded { value in
                let t = value.translation
                guard abs(t.width) > 70, abs(t.width) > abs(t.height) * 1.5 else { return }
                model.select(day: model.dayOffset + (t.width < 0 ? 1 : -1))
            }
    }
}

/// 週の帯。下の取っ手を引くと、指に付いて月の表示に開く
private struct PAMonthStrip: View {
    let model: PAModel
    @Namespace private var selection
    @ScaledMetric(relativeTo: .body) private var baseRow: CGFloat = 52
    @GestureState(resetTransaction: Transaction(animation: .snappy)) private var drag: CGFloat = 0

    private var store: ProtoStore { model.store }
    private var rowHeight: CGFloat { min(baseRow, 72) }

    private var progress: CGFloat {
        let base: CGFloat = model.monthExpanded ? 1 : 0
        return min(1, max(0, base + drag / (rowHeight * 5)))
    }

    var body: some View {
        let days = store.monthGrid(containing: store.day(model.dayOffset))
        let selectedRow = (days.firstIndex { store.isSameDay($0, store.day(model.dayOffset)) } ?? 0) / 7
        VStack(spacing: 4) {
            weekdayHeader
            grid(days: days, selectedRow: selectedRow)
            handle
        }
        .padding(.horizontal, 10)
        .padding(.top, 4)
        .background(
            Color(uiColor: .secondarySystemGroupedBackground),
            in: UnevenRoundedRectangle(bottomLeadingRadius: 28, bottomTrailingRadius: 28, style: .continuous)
        )
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
    }

    private var weekdayHeader: some View {
        HStack(spacing: 0) {
            ForEach(["月", "火", "水", "木", "金", "土", "日"], id: \.self) { name in
                Text(name)
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity)
            }
        }
        .accessibilityHidden(true)
    }

    private func grid(days: [Date], selectedRow: Int) -> some View {
        let shift = -(1 - progress) * CGFloat(selectedRow) * rowHeight
        let height = rowHeight * (1 + 5 * progress)
        return VStack(spacing: 0) {
            ForEach(0..<6, id: \.self) { row in
                let visible = row == selectedRow || model.monthExpanded
                HStack(spacing: 0) {
                    ForEach(Array(days[(row * 7)..<(row * 7 + 7)]), id: \.self) { day in
                        cell(day)
                    }
                }
                .opacity(row == selectedRow ? 1 : Double(progress))
                .allowsHitTesting(visible)
                .accessibilityHidden(!visible)
            }
        }
        .offset(y: shift)
        .frame(height: height, alignment: .top)
        .clipped()
    }

    private func cell(_ day: Date) -> some View {
        let selected = store.isSameDay(day, store.day(model.dayOffset))
        let today = store.isSameDay(day, store.today)
        let inMonth = ProtoStore.calendar.isDate(day, equalTo: store.day(model.dayOffset), toGranularity: .month)
        let numberColor: Color = selected ? .white : (today ? .red : .primary)
        return Button {
            let offset = ProtoStore.calendar.dateComponents([.day], from: store.today, to: day).day ?? 0
            model.select(day: offset)
        } label: {
            VStack(spacing: 3) {
                Text("\(store.dayNumber(day))")
                    .font(.body.weight(today || selected ? .bold : .regular).monospacedDigit())
                    .foregroundStyle(numberColor)
                    .frame(width: 34, height: 34)
                    .background {
                        if selected {
                            Circle()
                                .fill(today ? Color.red : Color.accentColor)
                                .matchedGeometryEffect(id: "day", in: selection)
                        }
                    }
                marks(day)
            }
            .opacity(inMonth ? 1 : 0.4)
            .frame(maxWidth: .infinity)
            .frame(height: rowHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(PAPressStyle())
        .accessibilityLabel(spoken(day))
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    /// 丸＝授業、ひし形＝締切、四角＝予定（色だけでなく形で分ける）
    private func marks(_ day: Date) -> some View {
        HStack(spacing: 3) {
            if !store.lessons(on: day).isEmpty {
                Circle().fill(Color.secondary).frame(width: 5, height: 5)
            }
            if !store.due(on: day).isEmpty {
                Rectangle().fill(Color.red).frame(width: 5, height: 5).rotationEffect(.degrees(45))
            }
            if !store.events(on: day).isEmpty {
                RoundedRectangle(cornerRadius: 1).fill(Color.orange).frame(width: 7, height: 4)
            }
        }
        .frame(height: 7)
    }

    private func spoken(_ day: Date) -> String {
        var parts = [store.date(day)]
        let lessons = store.lessons(on: day).count
        let due = store.due(on: day).count
        let events = store.events(on: day).count
        if lessons > 0 { parts.append("授業\(lessons)件") }
        if due > 0 { parts.append("締切\(due)件") }
        if events > 0 { parts.append("予定\(events)件") }
        return parts.joined(separator: "、")
    }

    private var handle: some View {
        Button {
            model.setMonth(expanded: !model.monthExpanded)
        } label: {
            Capsule()
                .fill(Color.secondary.opacity(0.5))
                .frame(width: 40, height: 5)
                .frame(maxWidth: .infinity, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PAPressStyle())
        .highPriorityGesture(pull)
        .accessibilityLabel(model.monthExpanded ? "週の表示にする" : "月の表示にする")
    }

    private var pull: some Gesture {
        DragGesture(minimumDistance: 6, coordinateSpace: .global)
            .updating($drag) { value, state, _ in state = value.translation.height }
            .onEnded { value in
                let predicted = value.predictedEndTranslation.height
                if predicted > 60 { model.setMonth(expanded: true) }
                if predicted < -60 { model.setMonth(expanded: false) }
            }
    }
}

private struct PAAgenda: View {
    let model: PAModel
    let date: Date
    let namespace: Namespace.ID

    private var store: ProtoStore { model.store }

    var body: some View {
        let lessons = store.lessons(on: date)
        let events = store.events(on: date)
        let due = store.due(on: date)
        VStack(alignment: .leading, spacing: 10) {
            Text(heading)
                .font(.title2.bold())
                .accessibilityAddTraits(.isHeader)
            if let holiday = store.holiday(on: date) {
                Label("\(holiday)（休日）", systemImage: "sun.max.fill")
                    .font(.headline)
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Color.red.opacity(0.14), in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            }
            ForEach(lessons) { lesson in
                PALessonRow(lesson: lesson, course: store.course(lesson.courseID))
                    .modifier(PARecede())
            }
            ForEach(events) { event in
                PAEventRow(event: event)
                    .modifier(PARecede())
            }
            if !due.isEmpty {
                Text("締切")
                    .font(.title3.bold())
                    .padding(.top, 8)
                ForEach(due) { task in
                    PATaskCard(model: model, task: task, isHero: false)
                        .matchedTransitionSource(id: task.id, in: namespace) { source in
                            source.clipShape(RoundedRectangle(cornerRadius: 26, style: .continuous))
                        }
                        .modifier(PARecede())
                }
            }
            if lessons.isEmpty && events.isEmpty && due.isEmpty {
                ContentUnavailableView("予定はありません", systemImage: "cup.and.saucer")
            }
        }
    }

    private var heading: String {
        let relative = store.relativeDay(date)
        let full = store.date(date)
        return relative == full ? full : "\(relative)　\(full)"
    }
}

private struct PALessonRow: View {
    let lesson: ProtoLesson
    let course: ProtoCourse

    var body: some View {
        PATimelineRow(start: lesson.start, end: lesson.end, color: barColor) {
            Text("\(lesson.period)限　\(course.name)")
                .font(.headline)
                .strikethrough(lesson.cancelled)
                .foregroundStyle(lesson.cancelled ? Color.secondary : Color.primary)
            if lesson.cancelled {
                badge("休講", "xmark.circle.fill", .red)
            } else {
                Label(lesson.room, systemImage: "mappin.and.ellipse")
                    .font(lesson.roomChanged ? .title3.bold() : .subheadline)
            }
            if lesson.roomChanged {
                badge("教室変更", "arrow.triangle.swap", .orange)
                Text("いつもは \(course.room)")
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

    private var barColor: Color {
        lesson.cancelled ? .gray : PACourseColor.color(lesson.courseID)
    }

    private func badge(_ text: String, _ symbol: String, _ color: Color) -> some View {
        Label(text, systemImage: symbol)
            .font(.footnote.weight(.bold))
            .foregroundStyle(.primary)
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(color.opacity(0.22), in: Capsule())
    }
}

private struct PAEventRow: View {
    let event: ProtoEvent

    var body: some View {
        PATimelineRow(start: event.start ?? "終日", end: event.end ?? "", color: .orange) {
            Text(event.title)
                .font(.headline)
            Label(event.tag, systemImage: "tag")
                .font(.footnote.weight(.semibold))
                .foregroundStyle(.secondary)
            if !event.place.isEmpty {
                Label(event.place, systemImage: "mappin.and.ellipse")
                    .font(.subheadline)
            }
        }
    }
}

private struct PATimelineRow<Content: View>: View {
    @ScaledMetric(relativeTo: .subheadline) var timeWidth: CGFloat = 48
    let start: String
    let end: String
    let color: Color
    @ViewBuilder let content: Content

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .trailing, spacing: 2) {
                Text(start).font(.subheadline.weight(.semibold))
                Text(end).font(.caption).foregroundStyle(.secondary)
            }
            .monospacedDigit()
            .frame(width: timeWidth, alignment: .trailing)
            Capsule()
                .fill(color)
                .frame(width: 5)
            VStack(alignment: .leading, spacing: 6) {
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(14)
        .background(Color(uiColor: .secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 20, style: .continuous))
        .accessibilityElement(children: .combine)
    }
}
#endif
