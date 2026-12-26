import KadaiCore
import SwiftUI

/// 授業日程：Qの期間と、授業がない日・祝日の授業・行事
struct AdminCalendarList: View {
    private struct Term {
        var start = Date()
        var end = Date()
    }

    @EnvironmentObject private var model: AppModel
    @State private var quarters: AdminQuarters?
    @State private var days: [AdminAcademicDay] = []
    @State private var error: String?
    @State private var busy = false
    @State private var deleting: AdminAcademicDay?

    // Q の入力
    @State private var year = KadaiDate.jst.component(.year, from: Date())
    @State private var ranges = Array(repeating: Term(), count: 4)
    @State private var saved = false

    // 日の追加
    @State private var kind = "no_class"
    @State private var start = Date()
    @State private var isRange = false
    @State private var end = Date()
    @State private var title = ""
    @State private var swap = -1

    var body: some View {
        AdminList(ready: quarters != nil, error: error, reload: load) {
            quarterSections
            addSection
            Section {
                if days.isEmpty { Text("まだありません。").font(.footnote).foregroundStyle(Theme.muted) }
                ForEach(days) { d in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(d.title).font(.subheadline.weight(.semibold))
                            Text(describe(d)).font(.footnote).foregroundStyle(Theme.muted)
                        }
                        Spacer()
                        Button("消す", role: .destructive) { deleting = d }.buttonStyle(.bordered).controlSize(.small)
                    }
                }
            } header: {
                SectionTitle("入力済みの日")
            }
            .kadaiRow()
        }
        .environment(\.timeZone, KadaiDate.jstZone)
        .environment(\.calendar, KadaiDate.jst)
        .environment(\.locale, Locale(identifier: "ja_JP"))
        .alert("消しますか？", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), presenting: deleting) { d in
            Button("消す", role: .destructive) { Task { await remove(d) } }
            Button("やめる", role: .cancel) {}
        } message: { d in
            Text("\(d.title)（\(d.startDate)）")
        }
    }

    @ViewBuilder
    private var quarterSections: some View {
        Section {
            if let c = quarters?.current {
                AdminRow("今のQ", "\(c.year)年度 \(c.quarter)Q\(c.estimated ? "（推定）" : "")")
                AdminRow("期間", "\(c.startDate)〜\(c.endDate)")
            } else {
                AdminRow("今のQ", "未設定")
            }
            Stepper("入力する年度：\(String(year))年度", value: $year, in: 2020...2100)
            ForEach(0..<4, id: \.self) { i in
                VStack(alignment: .leading, spacing: 4) {
                    Text("\(i + 1)Q").font(.subheadline.weight(.bold))
                    DatePicker("最初の授業", selection: $ranges[i].start, displayedComponents: .date)
                    DatePicker("最後の授業", selection: $ranges[i].end, displayedComponents: .date)
                }
            }
            Button("\(String(year))年度の日程を保存") { Task { await saveQuarters() } }.disabled(busy)
            if saved { Text("保存しました。").font(.footnote).foregroundStyle(Theme.muted) }
        } header: {
            SectionTitle("Qの期間")
        } footer: {
            Text("生産工学部の「授業日程」PDF（毎年3月ごろ公開）で確認できます。")
        }
        .kadaiRow()
        .onChange(of: year) { _, _ in fill() }
    }

    private var addSection: some View {
        Section {
            Picker("種類", selection: $kind) {
                Text("授業なし").tag("no_class")
                Text("授業あり（祝日でも）").tag("class")
                Text("行事").tag("event")
            }
            DatePicker("日付", selection: $start, displayedComponents: .date)
            Toggle("期間にする", isOn: $isRange)
            if isRange { DatePicker("終わり", selection: $end, displayedComponents: .date) }
            TextField("名前（例：冬休み・桜泉祭）", text: $title)
            if kind == "class" {
                Picker("振替", selection: $swap) {
                    Text("なし").tag(-1)
                    ForEach(0..<5, id: \.self) { Text("\(AdminAcademicDay.weekdays[$0])曜日の授業をする").tag($0) }
                }
            }
            Button("追加する") { Task { await add() } }
                .disabled(busy || title.trimmingCharacters(in: .whitespaces).isEmpty)
        } header: {
            SectionTitle("授業がない日・祝日の授業・行事")
        } footer: {
            Text("祝日は自動で「授業なし」になります。カレンダーに出ます。")
        }
        .kadaiRow()
    }

    private func describe(_ d: AdminAcademicDay) -> String {
        var text = d.startDate
        if d.endDate != d.startDate { text += "〜\(d.endDate)" }
        text += "（\(AdminAcademicDay.kindLabels[d.kind] ?? d.kind)"
        if let w = d.asWeekday, AdminAcademicDay.weekdays.indices.contains(w) { text += "・\(AdminAcademicDay.weekdays[w])曜日の授業" }
        return text + "）"
    }

    private static func text(_ date: Date) -> String {
        let c = KadaiDate.jst.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }

    /// 入力済みの年度なら、その値を入れておく
    private func fill() {
        saved = false
        for q in 1...4 {
            let p = quarters?.periods.first { $0.year == year && $0.quarter == q }
            // 未入力の年度は、4月から2か月ずつを目安に置く
            let fallback = KadaiDate.jst.date(from: DateComponents(year: year, month: 4 + (q - 1) * 3, day: 1)) ?? Date()
            ranges[q - 1] = Term(
                start: p.flatMap { WidgetText.date(day: $0.startDate) } ?? fallback,
                end: p.flatMap { WidgetText.date(day: $0.endDate) } ?? fallback
            )
        }
    }

    private func load() async {
        guard let api = model.services.api() else { return }
        do {
            quarters = try await api.adminQuarters()
            days = try await api.adminAcademicDays()
            if let current = quarters?.current { year = current.year }
            fill()
            error = nil
        } catch {
            self.error = model.message(for: error)
        }
    }

    private func run(_ work: (URLSessionKadaiAPI) async throws -> Void) async {
        guard let api = model.services.api(), !busy else { return }
        busy = true
        defer { busy = false }
        do {
            try await work(api)
            error = nil
        } catch {
            self.error = model.message(for: error)
        }
    }

    private func saveQuarters() async {
        saved = false
        let periods = ranges.enumerated().map { (quarter: $0.offset + 1, start: Self.text($0.element.start), end: Self.text($0.element.end)) }
        await run {
            quarters = try await $0.adminPutQuarters(year: year, periods: periods)
            saved = true
        }
    }

    private func add() async {
        await run {
            try await $0.adminAddAcademicDay(
                start: Self.text(start), end: isRange ? Self.text(end) : nil, kind: kind,
                title: title, asWeekday: kind == "class" && swap >= 0 ? swap : nil
            )
            title = ""
            swap = -1
            days = try await $0.adminAcademicDays()
        }
    }

    private func remove(_ d: AdminAcademicDay) async {
        await run {
            try await $0.adminDeleteAcademicDay(id: d.id)
            days.removeAll { $0.id == d.id }
        }
    }
}
