#if DEBUG
import SwiftUI

/// 日付の面。数字の上を透明なガラスが滑るので、下の数字が屈折して見える。
/// 指でなぞるとレンズが付いてきて、離すと日付に吸い付く。
struct PCDatePicker: View {
    let store: ProtoStore
    let selected: Date
    let showsMonth: Bool
    let onSelect: (Int) -> Void

    /// なぞっている指の位置（nil は吸い付いた状態）
    @State var finger: CGPoint?
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @ScaledMetric(relativeTo: .body) var rowHeight: CGFloat = 46

    private var accent: Color { PCTone.calendar.accent(scheme) }
    private var row: CGFloat { min(rowHeight, 62) }

    private var days: [Date] {
        if showsMonth { return store.monthGrid(containing: selected) }
        return store.week(containing: selected)
    }

    private var rows: Int { days.count / 7 }

    private var selectedIndex: Int {
        days.firstIndex { store.isSameDay($0, selected) } ?? 0
    }

    var body: some View {
        VStack(spacing: 4) {
            weekdays
            GeometryReader { proxy in
                board(width: proxy.size.width)
            }
            .frame(height: row * CGFloat(rows))
        }
        .padding(8)
        .pcSlab(28)
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
    }

    private var weekdays: some View {
        HStack(spacing: 0) {
            ForEach(store.week(containing: selected), id: \.self) { date in
                Text(store.weekday(date))
                    .font(.caption.weight(.bold))
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity)
            }
        }
        .accessibilityHidden(true)
    }

    private func board(width: CGFloat) -> some View {
        let cell = width / 7
        return ZStack(alignment: .topLeading) {
            grid(cell: cell)
            lens(cell: cell, width: width)
        }
        .contentShape(Rectangle())
        .highPriorityGesture(drag(cell: cell))
    }

    private func grid(cell: CGFloat) -> some View {
        let columns = Array(repeating: GridItem(.fixed(cell), spacing: 0), count: 7)
        return LazyVGrid(columns: columns, spacing: 0) {
            ForEach(days, id: \.self) { date in
                dayButton(date)
            }
        }
    }

    private func dayButton(_ date: Date) -> some View {
        let isSelected = store.isSameDay(date, selected)
        let isToday = store.isSameDay(date, store.today)
        return Button {
            onSelect(offset(of: date))
        } label: {
            VStack(spacing: 2) {
                Text("\(store.dayNumber(date))")
                    .font(.body.weight(isSelected || isToday ? .heavy : .regular))
                    .monospacedDigit()
                    .underline(isToday)
                    .foregroundStyle(numberColor(date, isToday: isToday))
                markers(date)
            }
            .frame(maxWidth: .infinity)
            .frame(height: row)
            .contentShape(Rectangle())
        }
        .buttonStyle(PCPressStyle())
        .accessibilityLabel(spoken(date))
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }

    private func numberColor(_ date: Date, isToday: Bool) -> Color {
        if store.holiday(on: date) != nil { return PCTone.urgent.accent(scheme) }
        if isToday { return accent }
        if showsMonth && !ProtoStore.calendar.isDate(date, equalTo: selected, toGranularity: .month) {
            return Color.secondary
        }
        return Color.primary
    }

    /// 授業は丸、予定はひし形、締切は旗
    private func markers(_ date: Date) -> some View {
        HStack(spacing: 2) {
            if !store.lessons(on: date).isEmpty { Image(systemName: "circle.fill") }
            if !store.events(on: date).isEmpty { Image(systemName: "diamond.fill") }
            if !store.due(on: date).isEmpty { Image(systemName: "flag.fill") }
        }
        .font(.system(size: 7))
        .foregroundStyle(accent)
        .frame(height: 9)
    }

    private func spoken(_ date: Date) -> String {
        var parts: [String] = [store.date(date)]
        if let holiday = store.holiday(on: date) { parts.append(holiday) }
        let lessons = store.lessons(on: date)
        if !lessons.isEmpty { parts.append("授業\(lessons.count)件") }
        if lessons.contains(where: { $0.cancelled }) { parts.append("休講あり") }
        if lessons.contains(where: { $0.roomChanged }) { parts.append("教室変更あり") }
        let events = store.events(on: date)
        if !events.isEmpty { parts.append("予定\(events.count)件") }
        let due = store.due(on: date)
        if !due.isEmpty { parts.append("締切\(due.count)件") }
        return parts.joined(separator: "、")
    }

    // MARK: - レンズ

    private func lens(cell: CGFloat, width: CGFloat) -> some View {
        let index = selectedIndex
        let restX = (CGFloat(index % 7) + 0.5) * cell
        let restY = (CGFloat(index / 7) + 0.5) * row
        let x = finger.map { min(max($0.x, cell / 2), width - cell / 2) } ?? restX
        let y = finger.map { min(max($0.y, row / 2), row * CGFloat(rows) - row / 2) } ?? restY
        let lifted = finger != nil && !reduceMotion
        // 指と吸い付き先の差だけ横に伸びる
        let stretch = lifted ? min(abs(x - restX) / cell, 1) * 0.3 : 0
        return Color.clear
            .frame(width: cell, height: row)
            .glassEffect(.clear.tint(accent.opacity(0.2)), in: Capsule())
            .overlay {
                Capsule().strokeBorder(accent, lineWidth: reduceTransparency ? 3 : 1.5)
            }
            .scaleEffect(x: lifted ? 1.25 + stretch : 1, y: lifted ? 1.2 : 1)
            .position(x: x, y: y)
            .animation(.spring(duration: 0.3, bounce: 0.35), value: lifted)
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }

    private func drag(cell: CGFloat) -> some Gesture {
        DragGesture(minimumDistance: 6)
            .onChanged { value in
                finger = value.location
                pick(value.location, cell: cell)
            }
            .onEnded { _ in
                withAnimation(.spring(duration: 0.45, bounce: 0.4)) { finger = nil }
            }
    }

    private func pick(_ point: CGPoint, cell: CGFloat) {
        let list = days
        let column = min(max(Int(point.x / cell), 0), 6)
        let line = min(max(Int(point.y / row), 0), rows - 1)
        let index = line * 7 + column
        guard index < list.count else { return }
        let date = list[index]
        // 月の面では、なぞっている途中に月が切り替わらないようにする
        if showsMonth && !ProtoStore.calendar.isDate(date, equalTo: selected, toGranularity: .month) { return }
        onSelect(offset(of: date))
    }

    private func offset(of date: Date) -> Int {
        ProtoStore.calendar.dateComponents([.day], from: store.today, to: date).day ?? 0
    }
}
#endif
