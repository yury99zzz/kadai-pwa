import KadaiCore
import SwiftUI

struct MaterialsRootView: View {
    @EnvironmentObject private var model: AppModel
    @State private var path: [MaterialsDestination] = []
    @State private var textbooks: [TextbookInfo] = []
    @State private var cachedEntries: [CachedMaterialEntry] = []
    @State private var expandedCourseIds: Set<Int> = []
    @State private var courseMaterials: [Int: CourseMaterialsResponse] = [:]
    @State private var courseErrors: [Int: String] = [:]
    @State private var loadingCourses: Set<Int> = []
    @AppStorage("materials.biologyExpanded") private var biologyExpanded = false

    private var selectedCourses: [CourseInfo] {
        model.courses
            .filter { $0.selected }
            .sorted { a, b in
                if a.isCurrent != b.isCurrent { return a.isCurrent && !b.isCurrent }
                return a.id < b.id
            }
    }

    var body: some View {
        NavigationStack(path: $path) {
            List {
                Section {
                    hubCards
                        .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 0))
                        .listRowBackground(Color.clear)
                }

                if !cachedEntries.isEmpty {
                    Section {
                        ForEach(cachedEntries) { entry in
                            Button {
                                path.append(.viewer(entry.ref))
                            } label: {
                                HStack(spacing: 10) {
                                    Image(systemName: entry.isPinned ? "pin.fill" : "arrow.down.circle.fill")
                                        .foregroundStyle(entry.isPinned ? Theme.accent : .secondary)
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(entry.ref.name)
                                            .font(.subheadline)
                                            .foregroundStyle(.primary)
                                            .lineLimit(2)
                                        Text("\(TextbookAnswerHelper.formatByteSize(entry.byteSize))\(entry.isPinned ? "・ピン留め" : "・キャッシュ")")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                    Spacer()
                                    Image(systemName: "chevron.right")
                                        .font(.caption)
                                        .foregroundStyle(.tertiary)
                                }
                            }
                            .buttonStyle(.plain)
                        }
                    } header: {
                        Text("端末に保存済み（圏外OK）")
                    }
                }

                if !textbooks.isEmpty {
                    Section("教科書") {
                        let grouped = TextbookAnswerHelper.groupTextbooks(textbooks)
                        ForEach(grouped) { entry in
                            switch entry {
                            case .single(let book):
                                textbookRow(book: book, label: book.name)
                            case .biologyGroup(let title, let lessons):
                                DisclosureGroup(title, isExpanded: $biologyExpanded) {
                                    ForEach(lessons) { lesson in
                                        textbookRow(book: lesson.book, label: lesson.label)
                                    }
                                }
                            }
                        }
                    }
                }

                if selectedCourses.isEmpty {
                    Section("授業資料") {
                        ContentUnavailableView {
                            Label("コースが未選択です", systemImage: "folder")
                        } description: {
                            Text("受講しているコースを選ぶと、ここに資料が出ます。")
                        } actions: {
                            Button("受講するコースを選ぶ") {
                                path.append(.courses)
                            }
                            .buttonStyle(.borderedProminent)
                        }
                        .listRowBackground(Color.clear)
                    }
                } else {
                    Section {
                        ForEach(selectedCourses, id: \.id) { course in
                            CourseMaterialsSectionView(
                                course: course,
                                isExpanded: bindingForCourse(course.id),
                                response: courseMaterials[course.id],
                                isLoading: loadingCourses.contains(course.id),
                                errorMessage: courseErrors[course.id],
                                onOpenDocument: { ref in
                                    path.append(.viewer(ref))
                                },
                                onRetry: {
                                    Task { await loadCourseMaterials(courseId: course.id) }
                                }
                            )
                        }
                    } header: {
                        Text("授業資料")
                    } footer: {
                        Text("学校のプリンターで印刷する時は、学校のパソコンを使ってください（スマホからの印刷は、学校の印刷サーバーの設定で通りません）。")
                    }
                }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .background(Theme.bg)
            .navigationTitle("授業")
            .navigationDestination(for: MaterialsDestination.self) { dest in
                switch dest {
                case .courses:
                    CoursesView { year, code in
                        path.append(.syllabusDetail(year: year, code: code))
                    }
                case .syllabus:
                    SyllabusSearchView { item in
                        path.append(.syllabusDetail(year: item.year, code: item.code))
                    }
                case .syllabusDetail(let year, let code):
                    SyllabusDetailView(year: year, code: code)
                case .viewer(let ref):
                    NativePdfViewerView(ref: ref)
                }
            }
            .refreshable {
                await refreshAll()
            }
            .onAppear {
                reloadCachedEntries()
                consumePendingDestination(model.openMaterialsDestination)
            }
            .onChange(of: path) { _, _ in
                reloadCachedEntries()
            }
            .onChange(of: model.openMaterialsDestination) { _, dest in
                consumePendingDestination(dest)
            }
            .task {
                await loadTextbooks()
            }
        }
    }

    private var hubCards: some View {
        HStack(spacing: 10) {
            Button {
                path.append(.syllabus)
            } label: {
                VStack(alignment: .leading, spacing: 6) {
                    Image(systemName: "magnifyingglass")
                        .font(.title3)
                        .foregroundStyle(Theme.accent)
                    Text("シラバス")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(.primary)
                    Text("授業を検索して内容・評価を見る")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                }
                .frame(maxWidth: .infinity, minHeight: 92, alignment: .topLeading)
                .card()
            }
            .buttonStyle(.plain)

            Button {
                path.append(.courses)
            } label: {
                VStack(alignment: .leading, spacing: 6) {
                    Image(systemName: "checklist")
                        .font(.title3)
                        .foregroundStyle(Theme.accent)
                    Text("受講するコース")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(.primary)
                    Text("一覧と通知に出すコースを選ぶ")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                }
                .frame(maxWidth: .infinity, minHeight: 92, alignment: .topLeading)
                .card()
            }
            .buttonStyle(.plain)
        }
    }

    private func textbookRow(book: TextbookInfo, label: String) -> some View {
        let ref = book.toDocumentRef()
        let isCached = model.services.materialCache.cachedFileURL(for: ref) != nil
        return Button {
            path.append(.viewer(ref))
        } label: {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(label)
                        .font(.subheadline)
                        .foregroundStyle(.primary)
                    HStack(spacing: 6) {
                        Text(TextbookAnswerHelper.formatByteSize(book.size))
                        if isCached {
                            Label("保存済み", systemImage: "checkmark.circle.fill")
                                .foregroundStyle(.green)
                        }
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)
                }
                Spacer()
                Text("開く")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Theme.accent)
            }
        }
        .buttonStyle(.plain)
    }

    private func bindingForCourse(_ courseId: Int) -> Binding<Bool> {
        Binding(
            get: { expandedCourseIds.contains(courseId) },
            set: { open in
                if open {
                    expandedCourseIds.insert(courseId)
                    Task { await loadCourseMaterials(courseId: courseId) }
                } else {
                    expandedCourseIds.remove(courseId)
                }
            }
        )
    }

    private func consumePendingDestination(_ dest: MaterialsDestination?) {
        guard let dest else { return }
        path = [dest]
        model.openMaterialsDestination = nil
    }

    private func reloadCachedEntries() {
        cachedEntries = model.services.materialCache.allEntries()
    }

    private func refreshAll() async {
        await model.sync()
        await loadTextbooks()
        for id in expandedCourseIds {
            await loadCourseMaterials(courseId: id)
        }
        reloadCachedEntries()
    }

    private func loadTextbooks() async {
        guard let api = model.services.api() else { return }
        do {
            textbooks = try await api.fetchTextbooks()
        } catch let e as KadaiAPIError where e == .unauthorized {
            model.handleUnauthorized()
        } catch {
            // 圏外時は一覧が空でも保存済みセクションから開ける
        }
    }

    private func loadCourseMaterials(courseId: Int) async {
        guard let api = model.services.api() else { return }
        loadingCourses.insert(courseId)
        courseErrors[courseId] = nil
        defer { loadingCourses.remove(courseId) }
        do {
            courseMaterials[courseId] = try await api.fetchCourseMaterials(courseId: courseId)
        } catch let e as KadaiAPIError where e == .unauthorized {
            model.handleUnauthorized()
        } catch {
            courseErrors[courseId] = "授業資料を読み込めませんでした。"
        }
    }
}

private struct CourseMaterialsSectionView: View {
    let course: CourseInfo
    @Binding var isExpanded: Bool
    let response: CourseMaterialsResponse?
    let isLoading: Bool
    let errorMessage: String?
    let onOpenDocument: (MaterialDocumentRef) -> Void
    let onRetry: () -> Void

    @State private var backupsExpanded = false

    var body: some View {
        DisclosureGroup(isExpanded: $isExpanded) {
            if isLoading && response == nil {
                HStack {
                    Spacer()
                    ProgressView()
                    Spacer()
                }
            } else if let errorMessage {
                VStack(alignment: .leading, spacing: 6) {
                    Text(errorMessage)
                        .font(.footnote)
                        .foregroundStyle(Theme.dangerRed)
                    Button("再読み込み", action: onRetry)
                        .font(.caption)
                        .buttonStyle(.bordered)
                }
            } else if let response {
                if !response.unblocked.isEmpty {
                    Text("解答表示版（空欄の目隠しを外した資料）")
                        .font(.caption.weight(.bold))
                        .foregroundStyle(.secondary)
                    ForEach(response.unblocked) { u in
                        documentButtonRow(
                            ref: u.toDocumentRef(),
                            meta: [TextbookAnswerHelper.formatByteSize(u.size), dateText(u.updatedAt)].filter { !$0.isEmpty }.joined(separator: "・"),
                            badge: "解答表示版",
                            badgeColor: .green
                        )
                    }
                }

                if !response.backups.isEmpty {
                    DisclosureGroup("バックアップ（先生がロックしても見られます・\(response.backups.count)件）", isExpanded: $backupsExpanded) {
                        ForEach(response.backups) { b in
                            documentButtonRow(
                                ref: b.toDocumentRef(),
                                meta: [TextbookAnswerHelper.formatByteSize(b.size), dateText(b.backedUpAt)].filter { !$0.isEmpty }.joined(separator: "・"),
                                badge: "バックアップ",
                                badgeColor: Theme.accent
                            )
                        }
                    }
                    .font(.caption.weight(.medium))
                }

                if !response.available, let reason = response.reason {
                    Text(reason)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                } else if response.available && response.groups.isEmpty && response.unblocked.isEmpty {
                    Text("資料はありません。")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }

                if response.available {
                    ForEach(Array(response.groups.enumerated()), id: \.offset) { _, group in
                        Text(group.name)
                            .font(.caption.weight(.bold))
                            .foregroundStyle(.secondary)
                        ForEach(group.files) { file in
                            materialFileRow(file)
                        }
                    }
                }
            }
        } label: {
            HStack(spacing: 6) {
                Text(course.name)
                    .font(.subheadline.weight(.semibold))
                if course.isCurrent {
                    Text("今のQ")
                        .font(.caption2.weight(.semibold))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Color.green.opacity(0.14))
                        .foregroundStyle(.green)
                        .clipShape(Capsule())
                }
            }
        }
    }

    @ViewBuilder
    private func materialFileRow(_ file: MaterialFile) -> some View {
        let meta = [
            TextbookAnswerHelper.formatByteSize(file.size),
            file.updatedAt.map(dateText) ?? ""
        ].filter { !$0.isEmpty }.joined(separator: "・")

        if !file.isAccessible {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(file.name)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    if !meta.isEmpty {
                        Text(meta)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
                Spacer()
                Text("公開前")
                    .font(.caption2.weight(.medium))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(Color(.tertiarySystemFill))
                    .foregroundStyle(.secondary)
                    .clipShape(Capsule())
            }
        } else {
            documentButtonRow(
                ref: file.toDocumentRef(),
                meta: meta,
                badge: file.backupId != nil ? "バックアップあり" : nil,
                badgeColor: Theme.accent
            )
        }
    }

    private func documentButtonRow(
        ref: MaterialDocumentRef,
        meta: String,
        badge: String?,
        badgeColor: Color
    ) -> some View {
        Button {
            onOpenDocument(ref)
        } label: {
            HStack {
                VStack(alignment: .leading, spacing: 3) {
                    Text(ref.name)
                        .font(.subheadline)
                        .foregroundStyle(.primary)
                        .multilineTextAlignment(.leading)
                    HStack(spacing: 6) {
                        if !meta.isEmpty {
                            Text(meta)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        if let badge {
                            Text(badge)
                                .font(.caption2.weight(.medium))
                                .padding(.horizontal, 6)
                                .padding(.vertical, 1)
                                .background(badgeColor.opacity(0.14))
                                .foregroundStyle(badgeColor)
                                .clipShape(Capsule())
                        }
                    }
                }
                Spacer()
                Text(ref.isPDF ? "開く" : "取り出す")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Theme.accent)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.borderless)
    }

    private func dateText(_ date: Date) -> String {
        let p = JSTFormat.dueParts(date)
        return "\(p.date) \(p.time)"
    }
}
