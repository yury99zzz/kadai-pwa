#if DEBUG
import SwiftUI

/// 暦。週の 1 行を指で引くと月に開き、下は 1 日の時間の流れ
struct PBCalendarView: View {
    let store: ProtoStore
    let model: PBModel
    let zoom: Namespace.ID

    @State private var position = ScrollPosition(edge: .top)
    @State private var condensed = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var selected: Date { store.day(model.dayOffset) }

    init(store: ProtoStore, model: PBModel, zoom: Namespace.ID) {
        self.store = store
        self.model = model
        self.zoom = zoom
    }

    var body: some View {
        VStack(spacing: 0) {
            PBDateHeader(store: store, model: model, condensed: condensed)
            PBMonthStrip(store: store, model: model)
            PBTheme.hair.frame(height: 0.5)
            agenda
        }
    }

    private var agenda: some View {
        ScrollView {
            PBAgenda(store: store, model: model, zoom: zoom, date: selected)
                .id(model.dayOffset)
                .transition(dayTransition)
                .padding(.horizontal, PBTheme.margin)
                .padding(.top, 8)
                .padding(.bottom, 160)
        }
        .scrollPosition($position)
        .scrollBounceBehavior(.always)
        .onScrollGeometryChange(for: Bool.self) { geometry in
            // 中身が短い日は縮めない（見出しの高さが変わって行き来するのを防ぐ）
            let room = geometry.contentSize.height - geometry.containerSize.height
            let offset = geometry.contentOffset.y + geometry.contentInsets.top
            return room > 120 && offset > 24
        } action: { _, value in
            withAnimation(model.spring) {
                condensed = value
                if value { model.monthOpen = false }
            }
        }
        .onChange(of: store.command) { _, command in
            scroll(command)
        }
    }

    private var dayTransition: AnyTransition {
        if reduceMotion { return .opacity }
        let edge: Edge = model.dayDirection > 0 ? .trailing : .leading
        return .push(from: edge)
    }

    private func scroll(_ command: ProtoCommand?) {
        guard model.tab == .calendar, model.path.isEmpty else { return }
        if case .scroll(let toBottom)? = command?.action {
            withAnimation(.smooth(duration: 1.0)) {
                position.scrollTo(edge: toBottom ? .bottom : .top)
            }
        }
    }
}

struct PBDateHeader: View {
    let store: ProtoStore
    let model: PBModel
    let condensed: Bool
    @ScaledMetric(relativeTo: .largeTitle) private var big: CGFloat = 56

    var body: some View {
        let date = store.day(model.dayOffset)
        let size: CGFloat = condensed ? big * 0.5 : big
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text("\(store.dayNumber(date))")
                .font(.system(size: size, weight: .light, design: .serif))
                .contentTransition(.numericText(value: Double(model.dayOffset)))
                .foregroundStyle(PBTheme.ink)
            VStack(alignment: .leading, spacing: 0) {
                Text("\(store.pbMonth(date))月 \(store.weekday(date))曜日")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(PBTheme.ink)
                if !condensed { subtitle(date) }
            }
            Spacer(minLength: 0)
            todayButton
        }
        .padding(.horizontal, PBTheme.margin)
        .padding(.top, condensed ? 4 : 14)
        .padding(.bottom, 4)
    }

    private func subtitle(_ date: Date) -> some View {
        let holiday = store.holiday(on: date)
        let text = holiday ?? (model.dayOffset == 0 ? "今日" : store.relativeDay(date))
        return Text(text)
            .font(.caption)
            .foregroundStyle(holiday == nil ? PBTheme.ink3 : PBTheme.shu)
    }

    @ViewBuilder
    private var todayButton: some View {
        if model.dayOffset != 0 {
            Button {
                model.select(day: 0)
            } label: {
                Text("今日へ")
                    .font(.subheadline.weight(.bold))
                    .foregroundStyle(PBTheme.ai)
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(PBPressStyle())
            .transition(.opacity)
        }
    }
}

/// 週 ↔ 月。指の位置のぶんだけ行が現れる
struct PBMonthStrip: View {
    let store: ProtoStore
    let model: PBModel

    @GestureState(resetTransaction: Transaction(animation: .spring(duration: 0.4, bounce: 0.18)))
    private var drag: CGFloat = 0
    @ScaledMetric(relativeTo: .body) private var cell: CGFloat = 52
    @Namespace private var ring

    private var openness: CGFloat {
        let base: CGFloat = model.monthOpen ? 1 : 0
        return min(1, max(0, base + drag / (cell * 5)))
    }

    var body: some View {
        VStack(spacing: 0) {
            weekdays
            grid
            controls
        }
        .padding(.horizontal, 12)
    }

    private var weekdays: some View {
        HStack(spacing: 0) {
            ForEach(["月", "火", "水", "木", "金", "土", "日"], id: \.self) { name in
                Text(name)
                    .font(.caption2)
                    .foregroundStyle(PBTheme.ink3)
                    .frame(maxWidth: .infinity)
            }
        }
        .accessibilityHidden(true)
    }

    private var grid: some View {
        let selected = store.day(model.dayOffset)
        let dates = store.monthGrid(containing: selected)
        let index = dates.firstIndex { store.isSameDay($0, selected) } ?? 0
        let row = index / 7
        let lift = -CGFloat(row) * cell * (1 - openness)
        let height = cell + cell * 5 * openness
        return VStack(spacing: 0) {
            ForEach(0..<6, id: \.self) { week in
                weekRow(Array(dates[(week * 7)..<(week * 7 + 7)]), selected: selected, visible: week == row || openness > 0.99)
                    .opacity(week == row ? 1 : Double(openness))
            }
        }
        .offset(y: lift)
        .frame(height: height, alignment: .top)
        .clipped()
        .contentShape(Rectangle())
        .simultaneousGesture(swipe)
    }

    private func weekRow(_ dates: [Date], selected: Date, visible: Bool) -> some View {
        HStack(spacing: 0) {
            ForEach(dates, id: \.self) { date in
                dayCell(date, selected: selected)
            }
        }
        .frame(height: cell)
        .allowsHitTesting(visible)
        .accessibilityHidden(!visible)
    }

    private func dayCell(_ date: Date, selected: Date) -> some View {
        let on = store.isSameDay(date, selected)
        let today = store.isSameDay(date, store.today)
        let inMonth = store.pbMonth(date) == store.pbMonth(selected)
        var color = inMonth ? PBTheme.ink : PBTheme.ink3
        if today || store.holiday(on: date) != nil { color = PBTheme.shu }
        if on { color = PBTheme.paper }
        return Button {
            model.select(day: store.pbOffset(of: date))
        } label: {
            VStack(spacing: 2) {
                Text("\(store.dayNumber(date))")
                    .font(.system(.body, design: .serif).weight(on || today ? .bold : .regular))
                    .foregroundStyle(color)
                    .frame(width: cell * 0.66, height: cell * 0.66)
                    .background { selection(on) }
                marks(date)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle(radius: 16))
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
        .accessibilityLabel(label(date))
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    @ViewBuilder
    private func selection(_ on: Bool) -> some View {
        if on {
            Circle()
                .fill(PBTheme.ink)
                .matchedGeometryEffect(id: "day", in: ring)
        }
    }

    /// 授業は横線、締切は点（形で区別する）
    private func marks(_ date: Date) -> some View {
        let lessons = !store.lessons(on: date).isEmpty
        let due = !store.due(on: date).isEmpty
        let event = !store.events(on: date).isEmpty
        return HStack(spacing: 3) {
            if lessons { Capsule().fill(PBTheme.ink3).frame(width: 9, height: 2) }
            if event { Circle().strokeBorder(PBTheme.ai, lineWidth: 1.2).frame(width: 5, height: 5) }
            if due { Circle().fill(PBTheme.shu).frame(width: 5, height: 5) }
        }
        .frame(height: 5)
    }

    private func label(_ date: Date) -> String {
        var parts = [store.date(date)]
        if let holiday = store.holiday(on: date) { parts.append(holiday) }
        if !store.lessons(on: date).isEmpty { parts.append("授業あり") }
        if !store.events(on: date).isEmpty { parts.append("予定あり") }
        if !store.due(on: date).isEmpty { parts.append("締切あり") }
        return parts.joined(separator: "、")
    }

    private var swipe: some Gesture {
        DragGesture(minimumDistance: 24)
            .onEnded { value in
                let x = value.translation.width
                guard abs(x) > 50, abs(x) > abs(value.translation.height) else { return }
                move(x < 0 ? 1 : -1)
            }
    }

    private func move(_ direction: Int) {
        if model.monthOpen {
            let date = store.day(model.dayOffset)
            let next = ProtoStore.calendar.date(byAdding: .month, value: direction, to: date) ?? date
            model.select(day: store.pbOffset(of: next))
        } else {
            model.select(day: model.dayOffset + 7 * direction)
        }
    }

    private var controls: some View {
        HStack {
            arrow("chevron.left", label: model.monthOpen ? "前の月" : "前の週", direction: -1)
            handle
            arrow("chevron.right", label: model.monthOpen ? "次の月" : "次の週", direction: 1)
        }
    }

    private func arrow(_ symbol: String, label: String, direction: Int) -> some View {
        Button {
            move(direction)
        } label: {
            Image(systemName: symbol)
                .font(.footnote.weight(.bold))
                .foregroundStyle(PBTheme.ink3)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle(radius: 22))
        .accessibilityLabel(label)
    }

    private var handle: some View {
        let stretch = 36 + 36 * openness
        return Button {
            withAnimation(model.spring) { model.monthOpen.toggle() }
            model.softTick += 1
        } label: {
            Capsule()
                .fill(PBTheme.ink3.opacity(0.6))
                .frame(width: stretch, height: 4)
                .frame(maxWidth: .infinity, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle())
        .highPriorityGesture(pullGesture)
        .accessibilityLabel(model.monthOpen ? "週の表示に戻す" : "月の表示を開く")
    }

    private var pullGesture: some Gesture {
        DragGesture(minimumDistance: 4, coordinateSpace: .global)
            .updating($drag) { value, state, _ in
                state = value.translation.height
            }
            .onEnded { value in
                let base: CGFloat = model.monthOpen ? 1 : 0
                let predicted = base + value.predictedEndTranslation.height / (cell * 5)
                withAnimation(model.spring) { model.monthOpen = predicted > 0.5 }
                model.softTick += 1
            }
    }
}
#endif
