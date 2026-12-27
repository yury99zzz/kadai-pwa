import KadaiCore
import SwiftUI

struct SyllabusDetailView: View {
    let year: Int
    let code: String

    @EnvironmentObject private var model: AppModel
    @State private var detail: SyllabusDetail?
    @State private var loading = true
    @State private var errorMessage: String?

    var body: some View {
        Group {
            if let detail {
                detailList(detail)
            } else if loading {
                ProgressView("読み込み中…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(Theme.bg)
            } else {
                ContentUnavailableView(
                    "シラバスが見つかりません",
                    systemImage: "doc.questionmark",
                    description: Text(errorMessage ?? "該当する科目情報が見つかりませんでした。")
                )
                .background(Theme.bg)
            }
        }
        .navigationTitle(detail?.name ?? "シラバス")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: "\(year)-\(code)") {
            await load()
        }
    }

    @ViewBuilder
    private func detailList(_ d: SyllabusDetail) -> some View {
        List {
            Section {
                if !d.nameEn.isEmpty {
                    Text(d.nameEn)
                        .font(.footnote)
                        .foregroundStyle(Theme.muted)
                }
                infoRow("開講年度", "\(d.year)年度")
                infoRow("授業コード", d.code)
                infoRow("学期", d.termText)
                infoRow("時間割", d.slotsText)
                if !d.classrooms.isEmpty {
                    let unique = uniqueClassrooms(d.classrooms)
                    infoRow("教室", unique.map { "\($0.slot)：\($0.rooms)" }.joined(separator: " / "))
                }
                infoRow("担当者", d.teachers)
                infoRow("学部・学科等", d.dept)
                infoRow("学年", d.grade)
                infoRow("単位数", d.credits)
            }

            proseSection("授業の目的と概要", body: d.purpose)
            proseSection("授業科目の教育課程内の位置づけと水準", body: d.position)
            proseSection("到達目標", body: d.goals)
            proseSection("成績評価方法", body: d.grading)
            proseSection("履修上の注意・学修上の助言", body: d.notes)

            if !d.plan.isEmpty {
                Section("授業計画") {
                    ForEach(Array(d.plan.enumerated()), id: \.offset) { _, p in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 6) {
                                Text(p.no)
                                    .font(.subheadline.weight(.semibold))
                                if !p.teacher.isEmpty {
                                    Text(p.teacher)
                                        .font(.caption)
                                        .foregroundStyle(Theme.muted)
                                }
                            }
                            if !p.body.isEmpty {
                                Text(p.body)
                                    .font(.footnote)
                                    .foregroundStyle(.primary)
                                    .textSelection(.enabled)
                            }
                        }
                        .padding(.vertical, 2)
                    }
                }
            }

            booksSection("教科書", books: d.textbooks)
            booksSection("参考書", books: d.references)
            proseSection("教員連絡先", body: d.contact)

            let extraKeys = d.extra.keys.sorted()
            ForEach(extraKeys, id: \.self) { k in
                if let val = d.extra[k], !val.isEmpty {
                    proseSection(k, body: val)
                }
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
    }

    @ViewBuilder
    private func infoRow(_ label: String, _ value: String) -> some View {
        if !value.isEmpty {
            if value.count > 24 {
                VStack(alignment: .leading, spacing: 4) {
                    Text(label)
                        .font(.caption)
                        .foregroundStyle(Theme.muted)
                    Text(value)
                        .font(.subheadline)
                        .textSelection(.enabled)
                }
            } else {
                LabeledContent(label, value: value)
            }
        }
    }

    @ViewBuilder
    private func proseSection(_ title: String, body: String) -> some View {
        if !body.isEmpty {
            Section(title) {
                Text(body)
                    .font(.footnote)
                    .textSelection(.enabled)
                    .padding(.vertical, 2)
            }
        }
    }

    @ViewBuilder
    private func booksSection(_ title: String, books: [[String: String]]) -> some View {
        if !books.isEmpty {
            Section(title) {
                ForEach(Array(books.enumerated()), id: \.offset) { _, b in
                    let heading = b["タイトル"] ?? b.values.filter { !$0.isEmpty }.joined(separator: " / ")
                    let meta = [b["著者名"], b["出版社"], b["ISBN"]].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " ／ ")
                    VStack(alignment: .leading, spacing: 2) {
                        Text(heading)
                            .font(.subheadline)
                            .textSelection(.enabled)
                        if !meta.isEmpty {
                            Text(meta)
                                .font(.caption)
                                .foregroundStyle(Theme.muted)
                                .textSelection(.enabled)
                        }
                    }
                    .padding(.vertical, 2)
                }
            }
        }
    }

    private func uniqueClassrooms(_ slots: [CourseTimetableSlot]) -> [CourseTimetableSlot] {
        var seen: Set<String> = []
        var out: [CourseTimetableSlot] = []
        for s in slots {
            let key = "\(s.slot)|\(s.rooms)"
            if seen.insert(key).inserted {
                out.append(s)
            }
        }
        return out
    }

    private func load() async {
        // 1. まず端末内 DB から 0.0 秒表示（圏外対応）
        if let local = try? model.services.db.syllabusItem(year: year, code: code) {
            let rooms = model.courses.first {
                $0.syllabusYear == year && $0.syllabusCode?.lowercased() == code.lowercased()
            }?.timetable ?? []
            detail = SyllabusDetail(offline: local, classrooms: rooms)
        }

        // 2. オンラインなら完全な詳細（教員連絡先・参考書・時間割教室等）で上書き
        if let api = model.services.api() {
            do {
                detail = try await api.fetchSyllabusDetail(year: year, code: code)
                errorMessage = nil
            } catch let e as KadaiAPIError where e == .unauthorized {
                model.handleUnauthorized()
            } catch {
                if detail == nil {
                    errorMessage = "圏外または取得エラーのため表示できませんでした。"
                }
            }
        }
        loading = false
    }
}
