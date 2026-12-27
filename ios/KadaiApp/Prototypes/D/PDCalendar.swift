#if DEBUG
import SwiftUI

/// 週と月が指で連続して伸び縮みするカレンダー。日は横に送る
struct PDCalendarView: View {
    let store: ProtoStore
    let model: PDModel
    let space: Namespace.ID

    var body: some View {
        VStack(spacing: 0) {
            PDCalendarHeader(store: store, model: model)
            PDGrid(store: store, model: model)
            PDDayPager(store: store, model: model, space: space)
        }
    }
}

private struct PDCalendarHeader: View {
    let store: ProtoStore
    let model: PDModel

    private var isMonth: Bool { model.monthExpand > 0.5 }
    private var step: Int { isMonth ? 28 : 7 }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(store.month(store.day(model.day)))
                .font(.title2.weight(.heavy))
                .contentTransition(.numericText())
                .padding(.trailing, 44)
                .accessibilityAddTraits(.isHeader)
            HStack(spacing: 8) {
                iconButton("chevron.left", label: isMonth ? "前の4週" : "前の週") {
                    model.selectDay(model.day - step)
                }
                iconButton("chevron.right", label: isMonth ? "次の4週" : "次の週") {
                    model.selectDay(model.day + step)
                }
                Spacer()
                textButton("今日") { model.selectDay(0) }
                textButton(isMonth ? "週にする" : "月にする") {
                    model.setMonth(isMonth ? 0 : 1)
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 8)
        .padding(.bottom, 6)
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
    }

    private func iconButton(_ symbol: String, label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.body.weight(.bold))
                .frame(width: 44, height: 44)
                .background(PDTheme.card, in: Circle())
        }
        .buttonStyle(PDPressStyle(depth: 0.82))
        .accessibilityLabel(label)
    }

    private func textButton(_ title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.subheadline.weight(.bold))
                .padding(.horizontal, 14)
                .frame(minHeight: 44)
                .background(PDTheme.card, in: Capsule())
        }
        .buttonStyle(PDPressStyle())
    }
}

/// 6 週ぶんを並べ、窓の高さと位置を指で変える
private struct PDGrid: View {
    let store: ProtoStore
    let model: PDModel

    private enum PDDragAxis { case vertical, horizontal }

    @State private var axis: PDDragAxis?
    @State private var base: CGFloat = 0
    @State private var shift: CGFloat = 0
    @Namespace private var selection
    @ScaledMetric(relativeTo: .callout) private var row: CGFloat = 52
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var rowHeight: CGFloat { min(row, 72) }

    var body: some View {
        let days = store.monthGrid(containing: store.day(model.day))
        let selected = store.day(model.day)
        let index = days.firstIndex(where: { store.isSameDay($0, selected) }) ?? 0
        let selectedRow = index / 7
        VStack(spacing: 2) {
            weekdays
            window(days: days, selectedRow: selectedRow)
            grabber
        }
        .padding(.horizontal, 12)
        .contentShape(Rectangle())
        .highPriorityGesture(drag)
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
    }

    private var weekdays: some View {
        HStack(spacing: 0) {
            ForEach(["月", "火", "水", "木", "金", "土", "日"], id: \.self) { name in
                Text(name)
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity)
            }
        }
        .accessibilityHidden(true)
    }

    private func window(days: [Date], selectedRow: Int) -> some View {
        let height = rowHeight * (1 + 5 * model.monthExpand)
        let lift = -CGFloat(selectedRow) * rowHeight * (1 - model.monthExpand)
        return VStack(spacing: 0) {
            ForEach(0..<6, id: \.self) { week in
                weekRow(days: days, week: week)
                    .opacity(rowOpacity(week, selectedRow: selectedRow))
                    .accessibilityHidden(week != selectedRow && model.monthExpand < 0.5)
            }
        }
        .offset(x: shift, y: lift)
        .frame(height: max(rowHeight * 0.8, height), alignment: .top)
        .clipped()
    }

    private func rowOpacity(_ week: Int, selectedRow: Int) -> Double {
        if week == selectedRow { return 1 }
        return Double(min(1, max(0, model.monthExpand * 1.3)))
    }

    private func weekRow(days: [Date], week: Int) -> some View {
        HStack(spacing: 0) {
            ForEach(0..<7, id: \.self) { column in
                cell(days[week * 7 + column])
            }
        }
        .frame(height: rowHeight)
    }

    private func cell(_ date: Date) -> some View {
        let offset = dayOffset(date)
        let current = store.day(model.day)
        let selected = store.isSameDay(date, current)
        let inMonth = ProtoStore.calendar.isDate(date, equalTo: current, toGranularity: .month)
        return Button {
            model.selectDay(offset)
        } label: {
            PDDayCell(
                store: store, date: date, selected: selected,
                dimmed: !inMonth && model.monthExpand > 0.5, selection: selection
            )
        }
        .buttonStyle(PDPressStyle(depth: 0.8))
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private func dayOffset(_ date: Date) -> Int {
        ProtoStore.calendar.dateComponents([.day], from: store.today, to: date).day ?? 0
    }

    private var grabber: some View {
        Capsule()
            .fill(Color.secondary.opacity(0.4))
            .frame(width: 36 + 24 * min(1, max(0, model.monthExpand)), height: 5)
            .frame(maxWidth: .infinity, minHeight: 20)
            .accessibilityHidden(true)
    }

    private var drag: some Gesture {
        DragGesture(minimumDistance: 10)
            .onChanged { value in
                if axis == nil {
                    let vertical = abs(value.translation.height) > abs(value.translation.width)
                    axis = vertical ? .vertical : .horizontal
                    base = model.monthExpand
                }
                if axis == .vertical {
                    stretch(value.translation.height)
                } else {
                    withAnimation(.interactiveSpring) { shift = value.translation.width }
                }
            }
            .onEnded { value in
                if axis == .vertical {
                    settleHeight(value.velocity.height)
                } else {
                    settlePage(value.translation.width, velocity: value.velocity.width)
                }
                axis = nil
            }
    }

    private func stretch(_ translation: CGFloat) {
        var next = base + translation / (rowHeight * 5)
        if next < 0 { next = pdRubber(next, limit: 0.08) }
        if next > 1 { next = 1 + pdRubber(next - 1, limit: 0.12) }
        withAnimation(.interactiveSpring) { model.monthExpand = next }
    }

    private func settleHeight(_ velocity: CGFloat) {
        let speed = velocity / (rowHeight * 5)
        let predicted = model.monthExpand + speed * 0.18
        model.setMonth(predicted > 0.5 ? 1 : 0, velocity: speed)
    }

    private func settlePage(_ translation: CGFloat, velocity: CGFloat) {
        let predicted = translation + velocity * 0.18
        let step = model.monthExpand > 0.5 ? 28 : 7
        let turn = abs(predicted) > 120
        if turn {
            model.selectDay(model.day + (predicted < 0 ? step : -step))
        }
        withAnimation(.spring(duration: 0.4, bounce: 0.25)) { shift = 0 }
    }
}

private struct PDDayCell: View {
    let store: ProtoStore
    let date: Date
    let selected: Bool
    let dimmed: Bool
    let selection: Namespace.ID

    var body: some View {
        let dueCount = store.due(on: date).filter { $0.status == .pending }.count
        let lessons = store.lessons(on: date)
        let cancelled = lessons.contains { $0.cancelled }
        let hasEvent = !store.events(on: date).isEmpty
        VStack(spacing: 2) {
            Text("\(store.dayNumber(date))")
                .font(.callout.weight(selected ? .black : .semibold).monospacedDigit())
                .foregroundStyle(numberColor)
                .frame(width: 34, height: 30)
                .background { marker }
            marks(dueCount: dueCount, cancelled: cancelled, hasEvent: hasEvent)
        }
        .opacity(dimmed ? 0.45 : 1)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken(dueCount: dueCount, lessons: lessons.count, cancelled: cancelled, hasEvent: hasEvent))
    }

    private var numberColor: Color {
        if selected { return PDTheme.onAccent }
        if store.isSameDay(date, store.today) { return PDTheme.accent }
        return Color.primary
    }

    @ViewBuilder
    private var marker: some View {
        if selected {
            RoundedRectangle(cornerRadius: 11)
                .fill(PDTheme.accent)
                .matchedGeometryEffect(id: "day", in: selection)
        } else if store.isSameDay(date, store.today) {
            RoundedRectangle(cornerRadius: 11).stroke(PDTheme.accent, lineWidth: 2)
        }
    }

    private func marks(dueCount: Int, cancelled: Bool, hasEvent: Bool) -> some View {
        HStack(spacing: 2) {
            if dueCount > 0 {
                Image(systemName: "flag.fill").foregroundStyle(PDTheme.hot)
            }
            if cancelled {
                Image(systemName: "xmark").foregroundStyle(PDTheme.warm)
            }
            if hasEvent {
                Image(systemName: "circle.fill").foregroundStyle(PDTheme.good)
            }
        }
        .font(.system(size: 7, weight: .black))
        .frame(height: 9)
    }

    private func spoken(dueCount: Int, lessons: Int, cancelled: Bool, hasEvent: Bool) -> String {
        var parts = [store.date(date), "授業\(lessons)件"]
        if cancelled { parts.append("休講あり") }
        if dueCount > 0 { parts.append("締切\(dueCount)件") }
        if hasEvent { parts.append("予定あり") }
        return parts.joined(separator: "、")
    }
}

/// 前後の日を横に並べ、指に付けて送る
private struct PDDayPager: View {
    let store: ProtoStore
    let model: PDModel
    let space: Namespace.ID
    @State private var drag: CGFloat = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        GeometryReader { geo in
            ZStack {
                ForEach((model.day - 1)...(model.day + 1), id: \.self) { offset in
                    page(offset, width: geo.size.width)
                }
            }
            .contentShape(Rectangle())
            .gesture(swipe(width: geo.size.width))
        }
        .clipped()
    }

    private func page(_ offset: Int, width: CGFloat) -> some View {
        let x = CGFloat(offset - model.day) * width + drag
        let still = reduceMotion
        let away = min(1, abs(x) / max(1, width))
        return PDDayPage(store: store, model: model, space: space, offset: offset)
            .frame(width: width)
            .scaleEffect(still ? 1 : 1 - away * 0.08)
            .opacity(1 - Double(away) * 0.6)
            .offset(x: x)
            .transition(.opacity)
            .accessibilityHidden(offset != model.day)
    }

    private func swipe(width: CGFloat) -> PDPan {
        PDPan(direction: .horizontal) { translation in
            withAnimation(.interactiveSpring) { drag = translation.width }
        } onEnd: { translation, velocity in
            let predicted = translation.width + velocity.width * 0.18
            var step = 0
            if predicted < -width * 0.4 { step = 1 }
            if predicted > width * 0.4 { step = -1 }
            let distance = CGFloat(-step) * width - drag
            let v = pdRelativeVelocity(velocity.width, distance: distance)
            withAnimation(.interpolatingSpring(duration: 0.4, bounce: 0.1, initialVelocity: v)) {
                model.day += step
                drag = 0
            }
        }
    }
}

private struct PDDayPage: View {
    let store: ProtoStore
    let model: PDModel
    let space: Namespace.ID
    let offset: Int
    @State private var position = ScrollPosition(edge: .top)

    private var date: Date { store.day(offset) }
    private var current: Bool { offset == model.day }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                title
                holiday
                lessons
                events
                dues
                if isFree { free }
            }
            .padding(.horizontal, 16)
            .padding(.top, 8)
            .padding(.bottom, 180)
        }
        .scrollPosition($position)
        .onScrollGeometryChange(for: Bool.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top > 24
        } action: { _, scrolled in
            // 下へ読み進めたら、月は週に畳む
            if scrolled && current && model.monthExpand > 0 { model.setMonth(0) }
        }
        .onChange(of: model.scrollTick) { _, _ in
            if !current || !model.onCalendar || model.openID != nil { return }
            withAnimation(.smooth(duration: 0.9)) {
                position.scrollTo(edge: model.scrollToBottom ? .bottom : .top)
            }
        }
    }

    private var title: some View {
        Text("\(store.relativeDay(date))の予定")
            .font(.headline)
            .accessibilityAddTraits(.isHeader)
    }

    @ViewBuilder
    private var holiday: some View {
        if let name = store.holiday(on: date) {
            Label("祝日：\(name)", systemImage: "sun.max.fill")
                .font(.body.weight(.bold))
                .foregroundStyle(PDTheme.hot)
        }
    }

    private var lessons: some View {
        ForEach(store.lessons(on: date)) { lesson in
            PDLessonRow(store: store, lesson: lesson)
                .modifier(PDRise())
        }
    }

    private var events: some View {
        ForEach(store.events(on: date)) { event in
            PDEventRow(event: event)
                .modifier(PDRise())
        }
    }

    private var dues: some View {
        ForEach(store.due(on: date)) { task in
            due(task)
                .modifier(PDRise())
        }
    }

    private func due(_ task: ProtoTask) -> some View {
        let opened = model.openID == task.id && model.origin == "cal"
        return VStack(alignment: .leading, spacing: 4) {
            Label(task.status == .done ? "締切（提出済み）" : "締切", systemImage: "flag.fill")
                .font(.caption.weight(.bold))
                .foregroundStyle(PDTheme.hot)
            Button {
                open(task.id)
            } label: {
                PDCardFace(store: store, task: task)
                    .background(PDTheme.card, in: RoundedRectangle(cornerRadius: 24))
            }
            .buttonStyle(PDPressStyle(depth: 0.965))
            .matchedGeometryEffect(id: "cal-\(task.id)", in: space, isSource: true)
            .opacity(opened ? 0.011 : 1)
        }
    }

    private func open(_ id: String) {
        model.origin = "cal"
        model.openSerial += 1
        if model.openID == id {
            withAnimation(.spring(duration: 0.45, bounce: 0.16)) { model.expanded = true }
        } else {
            model.openID = id
        }
    }

    private var isFree: Bool {
        store.lessons(on: date).isEmpty && store.events(on: date).isEmpty && store.due(on: date).isEmpty
    }

    private var free: some View {
        Label("何もない日", systemImage: "leaf")
            .font(.body)
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, minHeight: 100)
    }
}

/// 画面の端に近い行は、少し沈んで薄くなる
private struct PDRise: ViewModifier {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        let still = reduceMotion
        content.scrollTransition(.interactive) { view, phase in
            view
                .scaleEffect(still || phase.isIdentity ? 1 : 0.92)
                .opacity(phase.isIdentity ? 1 : 0.5)
        }
    }
}

private struct PDLessonRow: View {
    let store: ProtoStore
    let lesson: ProtoLesson

    private var course: ProtoCourse { store.course(lesson.courseID) }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            time
            VStack(alignment: .leading, spacing: 4) {
                badges
                Text(course.name)
                    .font(.body.weight(.bold))
                    .strikethrough(lesson.cancelled)
                if !lesson.room.isEmpty {
                    Label(lesson.room, systemImage: "mappin").font(.subheadline)
                }
                if let note = lesson.note {
                    Text(note).font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(14)
        .background(PDTheme.card, in: RoundedRectangle(cornerRadius: 22))
        .overlay { outline }
        .accessibilityElement(children: .combine)
    }

    private var time: some View {
        VStack(spacing: 2) {
            Text("\(lesson.period)限").font(.subheadline.weight(.heavy))
            Text(lesson.start).font(.caption.monospacedDigit())
            Text(lesson.end).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
        }
        .foregroundStyle(PDTheme.course(lesson.courseID))
        .frame(minWidth: 48)
    }

    @ViewBuilder
    private var badges: some View {
        if lesson.cancelled {
            Label("休講", systemImage: "xmark.octagon.fill")
                .font(.subheadline.weight(.heavy))
                .foregroundStyle(PDTheme.hot)
        }
        if lesson.roomChanged {
            Label("教室変更", systemImage: "arrow.left.arrow.right")
                .font(.subheadline.weight(.heavy))
                .foregroundStyle(PDTheme.warm)
        }
    }

    private var outline: some View {
        let changed = lesson.cancelled || lesson.roomChanged
        return RoundedRectangle(cornerRadius: 22)
            .strokeBorder(PDTheme.warm, style: StrokeStyle(lineWidth: 2, dash: [6, 4]))
            .opacity(changed ? 1 : 0)
    }
}

private struct PDEventRow: View {
    let event: ProtoEvent

    private var timeText: String {
        guard let start = event.start else { return "終日" }
        return "\(start)〜\(event.end ?? "")"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(event.tag)
                .font(.caption.weight(.heavy))
                .foregroundStyle(PDTheme.good)
            Text(event.title).font(.body.weight(.bold))
            Text(timeText).font(.subheadline.monospacedDigit())
            if !event.place.isEmpty {
                Label(event.place, systemImage: "mappin").font(.subheadline)
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(PDTheme.good.opacity(0.12), in: RoundedRectangle(cornerRadius: 22))
        .accessibilityElement(children: .combine)
    }
}
#endif
