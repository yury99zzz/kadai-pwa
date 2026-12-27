#if DEBUG
import SwiftUI

/// 1 本の路線（一覧にあたる画面）
struct PERouteView: View {
    let model: PEModel
    let space: Namespace.ID
    let bottomSpace: CGFloat

    @State var compact = false
    @State var userScrolling = false
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    var body: some View {
        ScrollViewReader { proxy in
            scroll
                .onChange(of: model.routeScroll) { _, request in
                    guard let request else { return }
                    withAnimation(model.motion) {
                        proxy.scrollTo(request.target, anchor: request.target == "bottom" ? .bottom : .top)
                    }
                }
        }
        .overlay(alignment: .top) { compactBar }
    }

    private var scroll: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                header.id("top")
                content
                Color.clear.frame(height: bottomSpace + 24).id("bottom")
            }
            .scrollTargetLayout()
            .padding(.horizontal, 16)
        }
        .onScrollGeometryChange(for: Bool.self) { geo in
            geo.contentOffset.y + geo.contentInsets.top > 150
        } action: { _, value in
            withAnimation(model.motion) { compact = value }
        }
        .onScrollPhaseChange { _, phase in
            userScrolling = phase == .interacting || phase == .decelerating
        }
        .onScrollTargetVisibilityChange(idType: String.self, threshold: 0.3) { ids in
            follow(ids)
        }
    }

    /// 指で送った時は、下の帯の日も付いてくる
    private func follow(_ ids: [String]) {
        guard userScrolling, model.filter == .pending else { return }
        let days = ids.compactMap { id -> Int? in
            id.hasPrefix("day-") ? Int(id.dropFirst(4)) : nil
        }
        if let first = days.min(), first != model.selected { model.selected = first }
    }

    private var header: some View {
        let reduce = reduceMotion
        return VStack(alignment: .leading, spacing: 12) {
            Text("みちのり")
                .font(.largeTitle.weight(.black))
                .accessibilityAddTraits(.isHeader)
            PEBoard(model: model, space: space)
            PEFilterBar(model: model)
        }
        .padding(.top, 8)
        .padding(.bottom, 16)
        .visualEffect { content, geo in
            let y = geo.frame(in: .scrollView).minY
            let gone: CGFloat = max(-y, 0)
            let fade = reduce ? 1 : max(0.2, 1 - gone / 280)
            return content
                .offset(y: reduce ? 0 : gone * 0.25)
                .opacity(fade)
        }
    }

    @ViewBuilder
    private var content: some View {
        if model.filter == .pending {
            pendingRoute
        } else {
            recordRoute
        }
    }

    @ViewBuilder
    private var pendingRoute: some View {
        if !model.overdueEarlier.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                heading("過ぎた締切（未提出）", note: nil, alert: true)
                ForEach(model.overdueEarlier) { task in
                    PEDeadlineRow(model: model, task: task, prefix: "route", space: space)
                }
            }
            .id("overdue")
        }
        ForEach(0..<model.span, id: \.self) { day in
            PEDaySection(model: model, day: day, prefix: "route", space: space)
                .id("day-\(day)")
        }
        undatedSection
    }

    /// 提出済み・ミュートは、締切の駅だけを並べる
    private var recordRoute: some View {
        let dated = model.store.tasks(model.filter).filter { $0.due != nil }
        return VStack(alignment: .leading, spacing: 0) {
            heading(model.filter.label + "の締切", note: nil, alert: false)
            if model.store.tasks(model.filter).isEmpty {
                Text("ここに止まる駅はありません")
                    .foregroundStyle(PEColor.sub)
                    .padding(.vertical, 24)
            }
            ForEach(dated) { task in
                Text(model.store.date(task.due))
                    .font(.caption.weight(.bold))
                    .foregroundStyle(PEColor.sub)
                    .padding(.bottom, 4)
                PEDeadlineRow(model: model, task: task, prefix: "route", space: space)
            }
            undatedSection
        }
    }

    @ViewBuilder
    private var undatedSection: some View {
        if !model.undated.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                heading("締切なし", note: "空いた時に", alert: false)
                ForEach(model.undated) { task in
                    PEDeadlineRow(model: model, task: task, prefix: "route", space: space)
                }
            }
        }
    }

    private func heading(_ title: String, note: String?, alert: Bool) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(title)
                .font(.title3.weight(.heavy))
                .foregroundStyle(alert ? PEColor.alert : PEColor.ink)
            if let note {
                Text(note).font(.caption).foregroundStyle(PEColor.sub)
            }
        }
        .padding(.vertical, 10)
        .accessibilityAddTraits(.isHeader)
    }

    @ViewBuilder
    private var compactBar: some View {
        if compact, let next = model.store.next {
            Button {
                model.routeScroll = PEScrollRequest(serial: Int.random(in: 1_000_000...9_000_000), target: "top")
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: "flag.fill")
                    Text(model.store.remainingText(next)).fontWeight(.heavy)
                    Text(next.title).lineLimit(1)
                }
                .font(.subheadline)
                .padding(.horizontal, 16)
                .frame(minHeight: 44)
                .glassEffect(.regular.interactive(), in: Capsule())
            }
            .buttonStyle(PEPressStyle())
            .padding(.horizontal, 48)
            .accessibilityHint("先頭へ戻ります")
            .transition(.move(edge: .top).combined(with: .opacity))
        }
    }
}

/// 1 日ぶんの駅
struct PEDaySection: View {
    let model: PEModel
    let day: Int
    let prefix: String
    let space: Namespace.ID

    @Environment(\.accessibilityReduceMotion) var reduceMotion

    var body: some View {
        let stops = model.stops(day: day, includeDone: prefix == "cal")
        let reduce = reduceMotion
        VStack(alignment: .leading, spacing: 0) {
            dayHeader
            if stops.isEmpty {
                PERow(time: "", symbol: "minus", color: PEColor.sub, dashed: true) {
                    Text("授業も予定もありません")
                        .font(.caption)
                        .foregroundStyle(PEColor.sub)
                        .padding(.top, 5)
                }
            }
            ForEach(stops) { stop in
                PEStopView(model: model, stop: stop, prefix: prefix, space: space)
                    .scrollTransition(.interactive) { content, phase in
                        content
                            .opacity(phase.isIdentity ? 1 : 0.35)
                            .scaleEffect(phase.isIdentity || reduce ? 1 : 0.94, anchor: .leading)
                    }
            }
        }
    }

    private var dayHeader: some View {
        let store = model.store
        let date = store.day(day)
        let free = model.freeSeconds(day: day, until: store.day(day + 1))
        return HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(store.relativeDay(date))
                .font(.title3.weight(.heavy))
            if day < 2 {
                Text(store.date(date)).font(.caption).foregroundStyle(PEColor.sub)
            }
            if let holiday = store.holiday(on: date) {
                PESign(text: holiday, symbol: "sun.max.fill", color: PEColor.alert)
            }
            Spacer(minLength: 4)
            Text("空き " + model.durationText(free))
                .font(.caption.weight(.semibold))
                .foregroundStyle(PEColor.free)
        }
        .padding(.top, 12)
        .padding(.bottom, 10)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}
#endif
