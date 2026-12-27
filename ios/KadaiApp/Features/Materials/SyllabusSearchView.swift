import KadaiCore
import SwiftUI

struct SyllabusSearchView: View {
    @EnvironmentObject private var model: AppModel

    @State private var query = ""
    @State private var filter = SyllabusSearchFilter()
    @State private var options = SyllabusFilterOptions(depts: [], grades: [], count: 0)
    @State private var items: [SyllabusItem] = []
    @State private var total = 0
    @State private var hasLoaded = false
    /// いま出している結果の条件（続きを足す時も同じ条件で引く）
    @State private var applied = SearchKey()

    private struct SearchKey: Equatable {
        var query = ""
        var filter = SyllabusSearchFilter()
    }

    let onSelect: (SyllabusItem) -> Void

    private let pageSize = 30
    private let weekdays = ["月", "火", "水", "木", "金"]

    var body: some View {
        List {
            Section {
                filterBar
                    .listRowInsets(EdgeInsets(top: 6, leading: 0, bottom: 6, trailing: 0))
                    .listRowBackground(Color.clear)
            }

            if hasLoaded && options.count == 0 {
                Section {
                    ContentUnavailableView {
                        Label("シラバスが未取得です", systemImage: "book.closed")
                    } description: {
                        Text("同期すると約2,400科目が端末に保存され、圏外でも検索できます。")
                    } actions: {
                        Button("今すぐ同期する") {
                            Task {
                                await model.sync()
                                loadOptionsAndReset()
                            }
                        }
                        .buttonStyle(.kadaiPrimary)
                    }
                    .listRowBackground(Color.clear)
                }
            } else if hasLoaded && items.isEmpty {
                Section {
                    ContentUnavailableView(
                        "条件に合うシラバスがありません",
                        systemImage: "magnifyingglass",
                        description: Text("言葉や絞り込みを変えて試してください。")
                    )
                    .listRowBackground(Color.clear)
                }
            } else if hasLoaded {
                Section {
                    ForEach(items) { item in
                        Button {
                            onSelect(item)
                        } label: {
                            syllabusRow(item)
                        }
                        .buttonStyle(.plain)
                    }
                    if items.count < total {
                        Button {
                            loadMore()
                        } label: {
                            HStack {
                                Spacer()
                                Text("さらに\(min(pageSize, total - items.count))件表示（全\(total)件）")
                                    .font(.subheadline.weight(.medium))
                                    .foregroundStyle(Theme.accent)
                                Spacer()
                            }
                        }
                    }
                } header: {
                    Text(items.count < total ? "\(total)件中 \(items.count)件を表示" : "\(total)件")
                }
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .navigationTitle("シラバス検索")
        .navigationBarTitleDisplayMode(.inline)
        .searchable(text: $query, prompt: "科目名・教員名・授業内容など")
        // 打っている間は待ち、画面の処理と別の所で引く
        .task(id: SearchKey(query: query, filter: filter)) { await searchAfterPause() }
        .onAppear {
            if !hasLoaded {
                loadOptionsAndReset()
            }
        }
    }

    private var filterBar: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                Menu {
                    Button("Q すべて") { filter.quarter = nil }
                    ForEach(1...4, id: \.self) { q in
                        Button("\(q)Q") { filter.quarter = q }
                    }
                } label: {
                    filterChip(title: filter.quarter.map { "\($0)Q" } ?? "Q", active: filter.quarter != nil)
                }

                Menu {
                    Button("曜日 すべて") { filter.weekday = nil }
                    ForEach(weekdays, id: \.self) { w in
                        Button("\(w)曜") { filter.weekday = w }
                    }
                } label: {
                    filterChip(title: filter.weekday.map { "\($0)曜" } ?? "曜日", active: filter.weekday != nil)
                }

                Menu {
                    Button("時限 すべて") { filter.period = nil }
                    ForEach(1...6, id: \.self) { p in
                        Button("\(p)限") { filter.period = p }
                    }
                } label: {
                    filterChip(title: filter.period.map { "\($0)限" } ?? "時限", active: filter.period != nil)
                }

                Menu {
                    Button("学年 すべて") { filter.grade = nil }
                    ForEach(options.grades, id: \.self) { g in
                        Button(g) { filter.grade = g }
                    }
                } label: {
                    filterChip(title: filter.grade ?? "学年", active: filter.grade != nil)
                }

                Menu {
                    Button("学科 すべて") { filter.dept = nil }
                    ForEach(options.depts, id: \.self) { d in
                        Button(SyllabusHelper.shortDept(d)) { filter.dept = d }
                    }
                } label: {
                    filterChip(
                        title: filter.dept.map { SyllabusHelper.shortDept($0) } ?? "学科",
                        active: filter.dept != nil
                    )
                }

                if !filter.isEmpty {
                    Button {
                        filter = SyllabusSearchFilter()
                    } label: {
                        Label("解除", systemImage: "xmark.circle.fill")
                            .font(.caption.weight(.medium))
                            .padding(.horizontal, 12)
                            .frame(minHeight: 44)
                            .background(Color(.tertiarySystemFill))
                            .foregroundStyle(Theme.muted)
                            .clipShape(Capsule())
                    }
                }
            }
            .padding(.horizontal, 16)
        }
    }

    private func filterChip(title: String, active: Bool) -> some View {
        HStack(spacing: 4) {
            Text(title)
            Image(systemName: "chevron.down")
                .font(.caption2)
        }
        .font(.caption.weight(active ? .semibold : .regular))
        .padding(.horizontal, 12)
        .frame(minHeight: 44)
        .background(active ? Theme.accent.opacity(0.15) : Color(.secondarySystemGroupedBackground))
        .foregroundStyle(active ? Theme.accent : .primary)
        .clipShape(Capsule())
        .overlay(
            Capsule()
                .stroke(active ? Theme.accent : Theme.line, lineWidth: 1)
        )
    }

    private func syllabusRow(_ item: SyllabusItem) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(item.name)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.primary)
            Text(item.teachers.isEmpty ? "担当者未定" : item.teachers)
                .font(.caption)
                .foregroundStyle(Theme.muted)
            HStack(spacing: 8) {
                let meta = [SyllabusHelper.shortDept(item.dept), item.grade].filter { !$0.isEmpty }.joined(separator: " ／ ")
                if !meta.isEmpty {
                    Text(meta)
                }
                let slots = SyllabusHelper.compactSlots(slotsText: item.slotsText, termText: item.termText)
                if !slots.isEmpty {
                    Text(slots)
                }
            }
            .font(.caption)
            .foregroundStyle(Theme.muted)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 2)
    }

    private func loadOptionsAndReset() {
        options = (try? model.services.db.syllabusFilterOptions()) ?? SyllabusFilterOptions(depts: [], grades: [], count: 0)
        resetSearch()
        hasLoaded = true
    }

    private func resetSearch() {
        let res = (try? model.services.db.searchSyllabus(query: query, filter: filter, limit: pageSize, offset: 0))
            ?? SyllabusSearchResult(total: 0, items: [])
        applied = SearchKey(query: query, filter: filter)
        total = res.total
        items = res.items
    }

    private func searchAfterPause() async {
        let key = SearchKey(query: query, filter: filter)
        guard hasLoaded, key != applied else { return }
        try? await Task.sleep(for: .milliseconds(250))
        if Task.isCancelled { return }
        let db = model.services.db
        let limit = pageSize
        let res = await Task.detached(priority: .userInitiated) {
            (try? db.searchSyllabus(query: key.query, filter: key.filter, limit: limit, offset: 0))
                ?? SyllabusSearchResult(total: 0, items: [])
        }.value
        if Task.isCancelled { return }
        applied = key
        total = res.total
        items = res.items
    }

    private func loadMore() {
        let res = (try? model.services.db.searchSyllabus(query: applied.query, filter: applied.filter, limit: pageSize, offset: items.count))
            ?? SyllabusSearchResult(total: total, items: [])
        items.append(contentsOf: res.items)
        total = res.total
    }
}
