#if DEBUG
import SwiftUI

/// 画面の下の帯：7 日ぶん。横になぞって日を選ぶ
struct PEBandView: View {
    let model: PEModel

    @State var width: CGFloat = 370
    @Namespace var marker

    private var first: Int {
        let s = model.selected
        let page = s >= 0 ? s / 7 : (s - 6) / 7
        return page * 7
    }

    var body: some View {
        VStack(spacing: 4) {
            controls
            days
        }
        .padding(.horizontal, 12)
        .padding(.top, 4)
        .padding(.bottom, 8)
        .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
    }

    private var controls: some View {
        HStack {
            arrow("chevron.left", label: "前の週", step: -7)
            Spacer()
            Button {
                model.setCalendar(true)
            } label: {
                Label("月を開く", systemImage: "chevron.compact.up")
                    .font(.footnote.weight(.bold))
                    .frame(minWidth: 140, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(PEPressStyle())
            Spacer()
            arrow("chevron.right", label: "次の週", step: 7)
        }
    }

    private func arrow(_ symbol: String, label: String, step: Int) -> some View {
        Button {
            model.select(model.selected + step)
        } label: {
            Image(systemName: symbol)
                .font(.footnote.weight(.bold))
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PEPressStyle())
        .accessibilityLabel(label)
    }

    private var days: some View {
        HStack(spacing: 0) {
            ForEach(first..<(first + 7), id: \.self) { day in
                cell(day)
            }
        }
        .onGeometryChange(for: CGFloat.self) { proxy in
            proxy.size.width
        } action: { value in
            width = value
        }
        .simultaneousGesture(scrub)
    }

    private var scrub: some Gesture {
        DragGesture(minimumDistance: 10)
            .onChanged { value in
                let t = value.translation
                if abs(t.width) <= abs(t.height) { return }
                let column = Int(value.location.x / max(width / 7, 1))
                let day = first + min(max(column, 0), 6)
                if day != model.selected { model.select(day) }
            }
    }

    private func cell(_ day: Int) -> some View {
        let store = model.store
        let date = store.day(day)
        let on = model.selected == day
        let deadlines = store.due(on: date).filter { $0.status == .pending }.count
        let lessons = store.lessons(on: date).filter { !$0.cancelled }.count
        return Button {
            model.select(day)
        } label: {
            VStack(spacing: 3) {
                Text(day == 0 ? "今日" : store.weekday(date))
                    .font(.caption2.weight(.semibold))
                Text("\(store.dayNumber(date))")
                    .font(.headline.weight(.heavy).monospacedDigit())
                PEMarks(lessons: lessons, deadlines: deadlines)
            }
            .foregroundStyle(on ? PEColor.onStrong : PEColor.ink)
            .frame(maxWidth: .infinity, minHeight: 58)
            .background {
                if on {
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .fill(PEColor.free)
                        .matchedGeometryEffect(id: "day", in: marker)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(PEPressStyle())
        .accessibilityLabel(store.date(date) + "、授業\(lessons)、締切\(deadlines)")
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// 授業は点、締切は旗と数（形でも区別する）
struct PEMarks: View {
    let lessons: Int
    let deadlines: Int

    var body: some View {
        HStack(spacing: 2) {
            ForEach(0..<min(lessons, 3), id: \.self) { _ in
                Circle().frame(width: 4, height: 4)
            }
            if deadlines > 0 {
                Image(systemName: "flag.fill")
                Text("\(deadlines)")
            }
        }
        .font(.system(size: 9, weight: .heavy))
        .frame(height: 11)
    }
}

/// 帯を引き上げた姿：月の表と、選んだ日の路線
struct PEMonthView: View {
    let model: PEModel
    let space: Namespace.ID
    let pullGesture: AnyGesture<Void>

    private var date: Date { model.store.day(model.selected) }
    private var columns: [GridItem] {
        Array(repeating: GridItem(.flexible(), spacing: 2), count: 7)
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(spacing: 8) {
                        grid.id("top")
                        PEDaySection(model: model, day: model.selected, prefix: "cal", space: space)
                            .id(model.selected)
                            .transition(.opacity)
                        Color.clear.frame(height: 60).id("bottom")
                    }
                    .padding(.horizontal, 16)
                }
                .onChange(of: model.calendarScroll) { _, request in
                    guard let request else { return }
                    withAnimation(model.motion) {
                        proxy.scrollTo(request.target, anchor: request.target == "bottom" ? .bottom : .top)
                    }
                }
            }
        }
    }

    private var header: some View {
        VStack(spacing: 2) {
            Capsule()
                .fill(PEColor.rail)
                .frame(width: 40, height: 5)
                .padding(.top, 8)
                .accessibilityHidden(true)
            HStack(spacing: 0) {
                Text(model.store.month(date))
                    .font(.title2.weight(.black))
                    .contentTransition(.numericText())
                Spacer(minLength: 4)
                monthButton("chevron.left", label: "前の月", step: -1)
                monthButton("chevron.right", label: "次の月", step: 1)
                Button {
                    model.setCalendar(false)
                } label: {
                    Label("路線へ", systemImage: "chevron.down")
                        .font(.subheadline.weight(.bold))
                        .frame(minHeight: 44)
                        .padding(.horizontal, 8)
                        .contentShape(Rectangle())
                }
                .buttonStyle(PEPressStyle())
            }
            .padding(.horizontal, 16)
            .padding(.trailing, 28)
        }
        .contentShape(Rectangle())
        .gesture(pullGesture)
    }

    private func monthButton(_ symbol: String, label: String, step: Int) -> some View {
        Button {
            let cal = ProtoStore.calendar
            if let moved = cal.date(byAdding: .month, value: step, to: date) {
                model.select(model.dayIndex(moved))
            }
        } label: {
            Image(systemName: symbol)
                .font(.headline)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PEPressStyle())
        .accessibilityLabel(label)
    }

    private var grid: some View {
        LazyVGrid(columns: columns, spacing: 2) {
            ForEach(["月", "火", "水", "木", "金", "土", "日"], id: \.self) { name in
                Text(name).font(.caption2.weight(.bold)).foregroundStyle(PEColor.sub)
            }
            ForEach(model.store.monthGrid(containing: date), id: \.self) { day in
                dayCell(day)
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
    }

    private func dayCell(_ day: Date) -> some View {
        let store = model.store
        let offset = model.dayIndex(day)
        let on = offset == model.selected
        let inMonth = ProtoStore.calendar.isDate(day, equalTo: date, toGranularity: .month)
        let deadlines = store.due(on: day).filter { $0.status == .pending }.count
        let lessons = store.lessons(on: day).filter { !$0.cancelled }.count
        return Button {
            model.select(offset)
        } label: {
            VStack(spacing: 2) {
                Text("\(store.dayNumber(day))")
                    .font(.subheadline.weight(offset == 0 ? .black : .medium).monospacedDigit())
                    .underline(offset == 0)
                PEMarks(lessons: lessons, deadlines: deadlines)
            }
            .foregroundStyle(on ? PEColor.onStrong : PEColor.ink)
            .opacity(inMonth || on ? 1 : 0.4)
            .frame(maxWidth: .infinity, minHeight: 44)
            .background {
                if on {
                    RoundedRectangle(cornerRadius: 12).fill(PEColor.free)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(PEPressStyle())
        .accessibilityLabel(store.date(day) + "、授業\(lessons)、締切\(deadlines)")
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}
#endif
