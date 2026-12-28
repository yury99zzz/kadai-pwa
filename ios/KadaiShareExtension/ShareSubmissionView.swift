import SwiftUI
import UIKit
import WidgetKit
import KadaiCore

/// 失敗の色。素の赤は明るい地の小さい字が読みにくいので、明暗で変える（本体の Theme と同じ値）
private enum ShareTint {
    static let danger = dynamic(light: Palette.dangerLight, dark: Palette.dangerDark)
    /// 副次の文字。`.secondary` より濃くして読みやすくする
    static let muted = Color.primary.opacity(0.7)

    private static func dynamic(light: UInt32, dark: UInt32) -> Color {
        Color(uiColor: UIColor { trait in
            let hex = trait.userInterfaceStyle == .dark ? dark : light
            return UIColor(
                red: CGFloat((hex >> 16) & 0xFF) / 255,
                green: CGFloat((hex >> 8) & 0xFF) / 255,
                blue: CGFloat(hex & 0xFF) / 255,
                alpha: 1
            )
        })
    }
}

struct ShareSubmissionView: View {
    let loadSharedItems: () async -> ShareViewController.SharedInput
    let onBusyChange: (Bool) -> Void
    let onClose: () -> Void

    @State private var payload: ShareViewController.SharedPayload = .empty
    @State private var notice: String?
    /// 提出・予約が済むたびに増やす（触覚）
    @State private var successTick = 0
    @State private var loading = true
    @State private var loggedIn = false
    @State private var canSubmitDirectly = false
    @State private var candidates: [PendingAssignmentSummary] = []
    @State private var selectedId: String = ""
    @State private var studentNumber = StudentNumberStore.shared.load()

    @State private var pdfs: [PDFUploadFile] = []
    @State private var building = false
    @State private var submitting = false
    @State private var submitted = false
    @State private var errorMessage: String?
    @State private var successMessage: String?
    @State private var showPreview = false
    @State private var showConfirmSubmit = false
    @State private var showScheduleConfirm = false
    /// 応答が返らず、届いたか分からない提出を送った時刻。確かめるまで出し直せない（二重提出を防ぐ）
    @State private var unconfirmedSince: Date?
    @State private var checking = false
    /// 選んでいる課題に、すでに自動提出の予約がある
    @State private var hasActiveSchedule = false

    private let sessionStore = SessionStore()

    private var selectedAssignment: PendingAssignmentSummary? {
        candidates.first { $0.id == selectedId }
    }

    private var overdueWarning: String {
        SubmissionRules.isOverdue(dueAt: selectedAssignment?.dueAt, now: Date())
            ? SubmissionRules.overdueWarning + "\n" : ""
    }

    private var validNumber: Bool {
        SubmissionNaming.isStudentNumber(studentNumber)
    }

    private var sourceCount: Int {
        switch payload {
        case .photos(let list, _): return list.count
        case .pdfs(let list, _): return list.count
        case .empty: return 0
        }
    }

    private var sourceNames: [String] {
        switch payload {
        case .photos(_, let names), .pdfs(_, let names): return names
        case .empty: return []
        }
    }

    /// 選んでいる課題に出せる数。名前の決まりがない授業は、提出の上限まで
    private var maxCount: Int {
        selectedAssignment?.submissionKind.map { SubmissionNaming.maxPhotos($0) } ?? MultipartFormData.maxFiles
    }

    private var isLocked: Bool {
        SubmissionRules.isLocked(unlockAt: selectedAssignment?.unlockAt, now: Date())
    }

    private func loadActiveSchedule() async {
        hasActiveSchedule = false
        guard isLocked, let item = selectedAssignment, let api = makeAPI() else { return }
        let state = try? await api.fetchSchedule(assignmentId: item.id)
        if Task.isCancelled { return }
        hasActiveSchedule = state?.status.isActive == true
    }

    private var generatedNames: [String] {
        guard let item = selectedAssignment, sourceCount > 0 else { return [] }
        guard let kind = item.submissionKind else { return PlainFileNaming.names(sourceNames) }
        guard validNumber else { return [] }
        let maxN = SubmissionNaming.maxPhotos(kind)
        return SubmissionNaming.buildPDFFileNames(
            studentNumber: studentNumber,
            kind: kind,
            count: min(sourceCount, maxN)
        )
    }

    var body: some View {
        NavigationStack {
            form
            .navigationTitle("Strokelyに提出")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("閉じる") { onClose() }
                        .disabled(submitting)
                }
            }
            .task { await initialize() }
            .task(id: selectedId) { await loadActiveSchedule() }
            .sheet(isPresented: $showPreview) {
                PDFPreviewSheet(files: pdfs)
            }
            .sheet(isPresented: $showScheduleConfirm) {
                let unlockText = unlockTimeText()
                PDFPreviewSheet(
                    files: pdfs,
                    headerTitle: "予約提出の確認",
                    confirmMessage: "この内容で \(unlockText) に自動で提出します。よろしいですか？",
                    confirmButtonTitle: "この内容で自動提出を予約する",
                    onConfirm: {
                        Task { await submit(scheduled: true) }
                    }
                )
            }
            .alert("Canvas に提出しますか？", isPresented: $showConfirmSubmit) {
                Button("提出する", role: .destructive) {
                    Task { await submit(scheduled: false) }
                }
                Button("キャンセル", role: .cancel) {}
            } message: {
                Text(confirmMessage)
            }
        }
    }

    private var form: some View {
        Form {
            stateSections
            resultSections
        }
        .interactiveDismissDisabled(submitting)
        .onChange(of: submitting) { _, busy in onBusyChange(busy) }
        .sensoryFeedback(.success, trigger: successTick)
        .sensoryFeedback(.error, trigger: errorMessage) { _, new in new != nil }
        // 結果は画面の下に出るので、読み上げでも知らせる
        .onChange(of: successMessage) { _, new in
            if let new { AccessibilityNotification.Announcement(new).post() }
        }
        .onChange(of: errorMessage) { _, new in
            if let new { AccessibilityNotification.Announcement(new).post() }
        }
    }

    @ViewBuilder
    private var stateSections: some View {
        if loading {
            Section {
                HStack(spacing: 10) {
                    ProgressView()
                    Text("読み込み中…")
                }
            }
        } else if !loggedIn {
            messageSection("先に「Strokely」アプリでログインしてください。")
        } else if sourceCount == 0 {
            messageSection("画像または PDF を読み込めませんでした。")
        } else if !canSubmitDirectly {
            messageSection("直接提出を使うには、アプリの設定画面から Canvas と連携してください。")
        } else if candidates.isEmpty {
            messageSection("ファイルを提出できる未提出の課題が見つかりません。")
        } else {
            assignmentSection
            filesSection
            actionSection
        }
    }

    private func messageSection(_ text: String) -> some View {
        Section {
            Text(text).foregroundStyle(ShareTint.muted)
        }
    }

    @ViewBuilder
    private var resultSections: some View {
        if let notice {
            Section {
                Label(notice, systemImage: "info.circle")
                    .font(.footnote.weight(.semibold))
            }
        }
        if let errorMessage {
            Section {
                Label(errorMessage, systemImage: "exclamationmark.triangle.fill")
                    .font(.footnote)
                    .foregroundStyle(ShareTint.danger)
            }
        }
        if let successMessage {
            Section {
                Label(successMessage, systemImage: "checkmark.circle.fill")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.primary)
            }
        }
        if unconfirmedSince != nil { unconfirmedSection }
    }

    private var unconfirmedSection: some View {
        Section {
            Text("提出できたか分かりません。出し直す前に、提出状況を確認してください。")
                .font(.footnote)
            Button {
                Task { await checkSubmission() }
            } label: {
                if checking {
                    ProgressView()
                } else {
                    Text("提出状況を確認する")
                }
            }
            .disabled(checking)
        }
    }

    private func checkSubmission() async {
        guard let sentAt = unconfirmedSince, let item = selectedAssignment, let api = makeAPI() else { return }
        checking = true
        defer { checking = false }
        do {
            let submission = try await api.fetchMySubmission(assignmentId: item.id)
            errorMessage = nil
            let sizes = UnconfirmedSubmission.load(assignmentId: item.id)?.sizes ?? []
            let outcome = submission.check(sentAt: sentAt, sizes: sizes)
            if outcome != .unreadable { UnconfirmedSubmission.clear(assignmentId: item.id) }
            switch outcome {
            case .arrived:
                unconfirmedSince = nil
                submitted = true
                markSubmitted(item.id)
                successMessage = "提出されていました（「閉じる」で戻れます）"
            case .notArrived:
                unconfirmedSince = nil
                errorMessage = "今の提出は届いていませんでした。もう一度提出できます。"
            case .unreadable:
                errorMessage = "提出状況を読めませんでした。Canvas で確認してください。"
            }
        } catch {
            errorMessage = "まだ確認できません。電波の良い所で、もう一度押してください。"
        }
    }

    private var confirmMessage: String {
        let head = [selectedAssignment?.title ?? "", selectedAssignment?.courseName ?? ""]
        return overdueWarning + (head + pdfs.map(\.name)).joined(separator: "\n")
    }

    private var assignmentSection: some View {
        Section(needsNumber ? "提出先と学生番号" : "提出先") {
            assignmentPicker
            if needsNumber {
                studentNumberField
            }
        }
    }

    /// 学生番号がファイル名に要る授業（構造力学）か
    private var needsNumber: Bool { selectedAssignment?.submissionKind != nil }

    private var assignmentPicker: some View {
        Picker("課題", selection: $selectedId) {
            ForEach(candidates) { item in
                Text(pickerLabel(item)).tag(item.id)
            }
        }
        .onChange(of: selectedId) { _, _ in
            pdfs = []
            submitted = false
            errorMessage = nil
            successMessage = nil
            unconfirmedSince = UnconfirmedSubmission.load(assignmentId: selectedId)?.sentAt
        }
        .onAppear { unconfirmedSince = UnconfirmedSubmission.load(assignmentId: selectedId)?.sentAt }
    }

    private func pickerLabel(_ item: PendingAssignmentSummary) -> String {
        let late = item.isOverdue(now: Date()) ? "【締切後】" : ""
        return "\(late)\(item.title)（\(item.courseName)）"
    }

    private var studentNumberField: some View {
        TextField("学生番号（下5桁・半角数字）", text: $studentNumber)
            .keyboardType(.numberPad)
            .onChange(of: studentNumber) { _, newValue in
                let filtered = SubmissionRules.sanitizeStudentNumber(newValue)
                if filtered != newValue { studentNumber = filtered }
                if SubmissionNaming.isStudentNumber(filtered) {
                    StudentNumberStore.shared.save(filtered)
                }
                pdfs = []
                submitted = false
            }
    }

    private var filesSection: some View {
        Section("作成される PDF（\(generatedNames.count) 件）") {
            if sourceCount > maxCount {
                Text("この課題は最大 \(maxCount) 枚までなので先頭 \(maxCount) 枚のみ使います。")
                    .font(.caption.weight(.semibold))
            }

            ForEach(generatedNames, id: \.self) { name in
                Text(name)
                    .font(.system(.caption, design: .monospaced))
            }

            Button {
                Task { await preparePDFs() }
            } label: {
                if building {
                    ProgressView()
                } else {
                    Text(pdfs.isEmpty ? "PDF を準備する" : "PDF をプレビューする")
                }
            }
            .disabled(building || generatedNames.isEmpty)
        }
    }

    private var actionSection: some View {
        Section {
            if !pdfs.isEmpty {
                if isLocked {
                    Button {
                        showScheduleConfirm = true
                    } label: {
                        if submitting {
                            ProgressView()
                        } else {
                            Text("解放されたら自動で提出する")
                        }
                    }
                    .disabled(submitting || submitted || hasActiveSchedule)
                    if hasActiveSchedule {
                        Text("すでに予約中です。作り直す時は、アプリで予約を取り消してください。")
                            .font(.footnote)
                            .foregroundStyle(ShareTint.muted)
                    }
                } else {
                    Button {
                        showConfirmSubmit = true
                    } label: {
                        if submitting {
                            ProgressView()
                        } else {
                            Text(submitted ? "提出済み" : "Canvas に提出する")
                        }
                    }
                    .disabled(submitting || submitted || unconfirmedSince != nil)
                }
            }
        }
    }

    // MARK: - 処理

    private func makeAPI() -> URLSessionKadaiAPI? {
        guard let url = sessionStore.serverURL, sessionStore.token != nil else { return nil }
        let store = sessionStore
        return URLSessionKadaiAPI(baseURL: url, tokenProvider: { store.token })
    }

    private func initialize() async {
        loading = true
        defer { loading = false }

        let input = await loadSharedItems()
        payload = input.payload
        notice = input.notice

        guard let api = makeAPI() else {
            loggedIn = false
            return
        }
        loggedIn = true

        do {
            async let linkTask = api.fetchCanvasLink()
            async let listTask = api.fetchPendingAssignmentsForShare()
            let (link, list) = try await (linkTask, listTask)
            canSubmitDirectly = link.canSubmitDirectly
            // これからの締切が近い順。過ぎた課題は最後（一番上が最初に選ばれるので、出し間違いを防ぐ）
            // 名前の決まりがない授業は、Canvas がファイルを受け付ける課題だけを候補にする
            let uploadable = await withTaskGroup(of: String?.self) { group in
                for item in list where item.submissionKind == nil && item.type == "assignment" {
                    group.addTask {
                        (try? await api.fetchAcceptsUpload(assignmentId: item.id)) == true ? item.id : nil
                    }
                }
                var ids = Set<String>()
                for await id in group { if let id { ids.insert(id) } }
                return ids
            }
            let eligible = PendingAssignmentSummary.orderedForShare(
                list.filter { $0.submissionKind != nil || uploadable.contains($0.id) }, now: Date()
            )
            candidates = eligible
            if let first = eligible.first {
                selectedId = first.id
            }
        } catch {
            errorMessage = UserMessage.text(for: error)
        }
    }

    private func preparePDFs() async {
        if !pdfs.isEmpty {
            showPreview = true
            return
        }
        guard !generatedNames.isEmpty else { return }
        building = true
        errorMessage = nil
        defer { building = false }

        StudentNumberStore.shared.save(studentNumber)
        let names = generatedNames

        let sources: [UploadSource]
        switch payload {
        case .photos(let list, _):
            sources = list.prefix(names.count).map { UploadSource.photo($0) }
        case .pdfs(let list, _):
            sources = list.prefix(names.count).map { UploadSource.pdf($0) }
        case .empty:
            return
        }

        do {
            pdfs = try await Task.detached(priority: .userInitiated) {
                try UploadBuilder.build(sources, names: names)
            }.value
            showPreview = true
        } catch {
            errorMessage = UserMessage.text(for: error)
        }
    }

    /// 提出できた課題は、アプリを開く前にウィジェットの一覧から外す
    private func markSubmitted(_ assignmentId: String) {
        WidgetStore.remove(ids: [assignmentId])
        WidgetCenter.shared.reloadAllTimelines()
        successTick += 1
    }

    private func submit(scheduled: Bool) async {
        guard let item = selectedAssignment, !pdfs.isEmpty, let api = makeAPI() else { return }
        submitting = true
        errorMessage = nil
        successMessage = nil
        defer { submitting = false }
        let sentAt = Date()

        do {
            if scheduled {
                _ = try await api.createSchedule(assignmentId: item.id, files: pdfs)
                submitted = true
                // 予約はまだ提出していないので、一覧には残す
                successTick += 1
                successMessage = "自動提出を予約しました（「閉じる」で戻れます）"
            } else {
                let res = try await api.submitAssignmentPDFs(assignmentId: item.id, files: pdfs)
                submitted = true
                markSubmitted(item.id)
                successMessage = "Canvas に \(res.submittedFiles) ファイルを提出しました（「閉じる」で戻れます）"
            }
        } catch let e as SubmissionAPIError where !scheduled && e.mayHaveBeenSubmitted {
            unconfirmedSince = sentAt
            UnconfirmedSubmission(sentAt: sentAt, sizes: pdfs.map(\.data.count)).save(assignmentId: item.id)
            errorMessage = e.errorDescription
        } catch {
            errorMessage = UserMessage.text(for: error)
        }
    }

    private func unlockTimeText() -> String {
        SubmissionRules.scheduledTimeText(unlockAt: selectedAssignment?.unlockAt)
    }
}
