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
    @State private var latest: [Int: LatestMaterial] = [:]
    @AppStorage("materials.biologyExpanded") private var biologyExpanded = false
    @AppStorage("materials.savedExpanded") private var savedExpanded = true
    @AppStorage("materials.pastExpanded") private var pastExpanded = false

    /// 今のQの授業を、週のはじめの時限から並べる
    private var currentCourses: [CourseInfo] {
        model.courses
            .filter { $0.selected && !$0.isPast }
            .sorted { (SyllabusHelper.slotOrder($0.timetable), $0.id) < (SyllabusHelper.slotOrder($1.timetable), $1.id) }
    }

    private var pastCourses: [CourseInfo] {
        model.courses.filter { $0.selected && $0.isPast }
    }

    var body: some View {
        NavigationStack(path: $path) {
            // 今の授業の資料を先に出し、たまに使うシラバスと受講するコースは下に置く
            List {
                currentSection
                textbookSection
                savedSection
                pastSection
                linkSection
            }
            .kadaiList()
            .navigationTitle("授業")
            .toolbarTitleDisplayMode(.inlineLarge)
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
                await loadLatest()
            }
        }
    }

    // MARK: - 一覧の区切り

    @ViewBuilder
    private var currentSection: some View {
        if currentCourses.isEmpty && pastCourses.isEmpty {
            Section {
                ContentUnavailableView {
                    Label("コースが未選択です", systemImage: "folder")
                } description: {
                    Text("受講しているコースを選ぶと、ここに資料が出ます。")
                } actions: {
                    Button("受講するコースを選ぶ") { path.append(.courses) }
                        .buttonStyle(.kadaiPrimary)
                }
                .listRowBackground(Color.clear)
            }
        } else {
            Section {
                if currentCourses.isEmpty {
                    Text("今のQの授業はありません。").foregroundStyle(.secondary)
                }
                ForEach(currentCourses, id: \.id) { courseRows($0) }
            } header: {
                sectionTitle("今のQの授業")
            }
            .kadaiRow()
        }
    }

    @ViewBuilder
    private var textbookSection: some View {
        if !textbooks.isEmpty {
            Section {
                ForEach(TextbookAnswerHelper.groupTextbooks(textbooks)) { entry in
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
            } header: {
                sectionTitle("教科書")
            }
            .kadaiRow()
        }
    }

    @ViewBuilder
    private var savedSection: some View {
        if !cachedEntries.isEmpty {
            Section {
                DisclosureGroup("端末に保存済み（\(cachedEntries.count)件）", isExpanded: $savedExpanded) {
                    ForEach(cachedEntries) { savedRow($0) }
                }
            } footer: {
                Text("電波がなくても開けます。")
            }
            .kadaiRow()
        }
    }

    @ViewBuilder
    private var pastSection: some View {
        if !pastCourses.isEmpty {
            Section {
                DisclosureGroup("終わったQ・前年度の資料（\(pastCourses.count)件）", isExpanded: $pastExpanded) {
                    ForEach(pastCourses, id: \.id) { courseRows($0) }
                }
            }
            .kadaiRow()
        }
    }

    private var linkSection: some View {
        Section {
            NavigationLink(value: MaterialsDestination.syllabus) {
                linkLabel("シラバス", note: "授業を検索して内容・評価方法を見る", icon: "magnifyingglass")
            }
            NavigationLink(value: MaterialsDestination.courses) {
                linkLabel("受講するコース", note: "課題の一覧と通知に出すコースを選ぶ", icon: "checklist")
            }
        } footer: {
            Text("学校のプリンターで印刷する時は、学校のパソコンを使ってください（スマホからは印刷できません）。")
        }
        .kadaiRow()
    }

    private func sectionTitle(_ text: String) -> some View {
        SectionTitle(text)
    }

    private func linkLabel(_ title: String, note: String, icon: String) -> some View {
        Label {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.body)
                Text(note).font(.footnote).foregroundStyle(.secondary)
            }
        } icon: {
            Image(systemName: icon)
        }
    }

    private func courseRows(_ course: CourseInfo) -> some View {
        CourseMaterialsSectionView(
            course: course,
            isExpanded: bindingForCourse(course.id),
            latest: latest[course.id],
            response: courseMaterials[course.id],
            isLoading: loadingCourses.contains(course.id),
            errorMessage: courseErrors[course.id],
            onOpenDocument: { path.append(.viewer($0)) },
            onRetry: { Task { await loadCourseMaterials(courseId: course.id) } }
        )
    }

    private func savedRow(_ entry: CachedMaterialEntry) -> some View {
        Button {
            path.append(.viewer(entry.ref))
        } label: {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(entry.ref.name)
                        .font(.body)
                        .foregroundStyle(.primary)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                    Text(TextbookAnswerHelper.formatByteSize(entry.byteSize))
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
                if entry.isPinned {
                    Image(systemName: "pin.fill")
                        .foregroundStyle(Theme.accent)
                        .accessibilityLabel("ピン留め")
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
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
                                .foregroundStyle(Theme.accent)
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
        await loadLatest()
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

    private func loadLatest() async {
        // 取れなくても、コースを開けばこれまでどおり見られる
        guard let list = try? await model.services.api()?.fetchLatestMaterials() else { return }
        latest = Dictionary(list.map { ($0.courseId, $0) }, uniquingKeysWith: { first, _ in first })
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
    let latest: LatestMaterial?
    let response: CourseMaterialsResponse?
    let isLoading: Bool
    let errorMessage: String?
    let onOpenDocument: (MaterialDocumentRef) -> Void
    let onRetry: () -> Void

    @State private var backupsExpanded = false

    @ViewBuilder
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
                        .buttonStyle(.kadaiSecondary)
                }
            } else if let response {
                if !response.unblocked.isEmpty {
                    Text("解答表示版")
                        .font(.caption.weight(.bold))
                        .foregroundStyle(.secondary)
                    ForEach(response.unblocked) { u in
                        documentButtonRow(
                            ref: u.toDocumentRef(),
                            meta: [TextbookAnswerHelper.formatByteSize(u.size), dateText(u.updatedAt)].filter { !$0.isEmpty }.joined(separator: "  "),
                            badge: "解答表示版",
                            badgeColor: Theme.accent
                        )
                    }
                }

                if !response.backups.isEmpty {
                    DisclosureGroup("バックアップ（\(response.backups.count)件）", isExpanded: $backupsExpanded) {
                        ForEach(response.backups) { b in
                            documentButtonRow(
                                ref: b.toDocumentRef(),
                                meta: [TextbookAnswerHelper.formatByteSize(b.size), dateText(b.backedUpAt)].filter { !$0.isEmpty }.joined(separator: "  "),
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
            VStack(alignment: .leading, spacing: 4) {
                Text(course.name).font(.body.weight(.semibold))
                if !course.timetable.isEmpty { ClassroomLines(slots: course.timetable) }
            }
            .padding(.vertical, 2)
        }

        // 閉じている時は、いちばん新しい資料だけをすぐ開けるようにする
        if !isExpanded, let latest {
            Button {
                onOpenDocument(latest.toDocumentRef())
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: "doc.text").foregroundStyle(Theme.accent)
                    Text(latest.name)
                        .foregroundStyle(Theme.accent)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                    Spacer(minLength: 0)
                    Text(JSTFormat.dueParts(latest.backedUpAt).date)
                        .monospacedDigit()
                        .foregroundStyle(.secondary)
                }
                .font(.subheadline)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .listRowSeparator(.hidden, edges: .top)
            .accessibilityLabel("最新の資料 \(latest.name)")
        }
    }

    @ViewBuilder
    private func materialFileRow(_ file: MaterialFile) -> some View {
        let meta = [
            TextbookAnswerHelper.formatByteSize(file.size),
            file.updatedAt.map(dateText) ?? ""
        ].filter { !$0.isEmpty }.joined(separator: "  ")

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
