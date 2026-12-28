import PhotosUI
import SwiftUI
import UIKit
import UniformTypeIdentifiers
import KadaiCore

/// 名前の決まりがない授業の「提出する」。公開前は予約の状態もここに出す。
struct FileSubmissionEntry: View {
    let assignment: LocalAssignment
    let onSubmitted: () -> Void

    @EnvironmentObject private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase
    @State private var open = false
    @State private var schedule: ScheduleState?
    @State private var cancelling = false
    @State private var confirmsCancel = false
    @State private var errorMessage: String?

    private var locked: Bool { SubmissionRules.isLocked(unlockAt: assignment.unlockAt, now: Date()) }

    private var title: String {
        if locked { return "公開されたら提出する" }
        return assignment.status == .done ? "もう一度提出する" : "提出する"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let schedule, schedule.status != .none, schedule.status != .cancelled {
                scheduleBox(schedule)
            }
            Button {
                open = true
            } label: {
                Text(title).frame(maxWidth: .infinity)
            }
            .prominent(assignment.status != .done && schedule?.status.isActive != true)
            .controlSize(.large)
            .disabled(schedule?.status.isActive == true)
            if let errorMessage {
                Text(errorMessage).font(.footnote).foregroundStyle(Theme.dangerRed)
            }
        }
        .task(id: assignment.id) { await loadSchedule() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { Task { await loadSchedule() } }
        }
        .sheet(isPresented: $open, onDismiss: { Task { await loadSchedule() } }) {
            FileSubmissionSheet(assignment: assignment, onSubmitted: onSubmitted)
                .holdsNavigation()
        }
        .alert("自動提出の予約を取り消しますか？", isPresented: $confirmsCancel) {
            Button("予約を取り消す", role: .destructive) { Task { await cancelSchedule() } }
            Button("戻る", role: .cancel) {}
        } message: {
            Text("預けている PDF はすぐに削除されます。")
        }
    }

    @ViewBuilder
    private func scheduleBox(_ s: ScheduleState) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            switch s.status {
            case .pending:
                Text("予約中：公開されたら自動で提出します").font(.subheadline.weight(.semibold))
            case .submitting:
                Text("自動提出を実行中です…").font(.subheadline.weight(.semibold))
            case .done:
                Text("予約していた PDF を自動提出しました").font(.subheadline.weight(.semibold))
            case .failed:
                Text("自動提出できませんでした（\(s.lastError ?? "Canvas を確認してください")）")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.dangerRed)
            case .cancelled, .none:
                EmptyView()
            }
            ForEach(s.fileNames, id: \.self) { Text($0).font(.footnote).foregroundStyle(Theme.muted) }
            if s.status == .pending {
                Button("予約を取り消す", role: .destructive) { confirmsCancel = true }
                    .buttonStyle(.kadaiSecondary)
                    .disabled(cancelling)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    private func loadSchedule() async {
        guard assignment.unlockAt != nil, let api = model.services.api() else { return }
        if let s = try? await api.fetchSchedule(assignmentId: assignment.id) { schedule = s }
    }

    private func cancelSchedule() async {
        guard let api = model.services.api() else { return }
        cancelling = true
        errorMessage = nil
        defer { cancelling = false }
        do {
            schedule = try await api.cancelSchedule(assignmentId: assignment.id)
            onSubmitted()
        } catch SubmissionAPIError.unauthorized {
            model.handleUnauthorized()
        } catch {
            errorMessage = UserMessage.text(for: error)
        }
    }
}

/// ファイル・写真・スキャンを選んで、提出先とファイル名を確かめてから Canvas に出す画面。
struct FileSubmissionSheet: View {
    let assignment: LocalAssignment
    let onSubmitted: () -> Void

    private struct Item: Identifiable {
        let id = UUID()
        var originalName: String
        var source: UploadSource
    }

    private enum Phase: Equatable {
        case editing
        case preparing
        case sending
        /// 通信が切れるなどして、Canvas に出たかどうか分からない
        case unknown
        case finished(String)
    }

    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss

    @State private var items: [Item] = []
    @State private var pickerItems: [PhotosPickerItem] = []
    @State private var importsFiles = false
    @State private var scans = false
    @State private var loadingPhotos = false
    @State private var phase = Phase.editing
    @State private var prepared: [PDFUploadFile] = []
    @State private var confirms = false
    @State private var confirmsSchedule = false
    @State private var sentAt = Date()
    @State private var checking = false
    @State private var message: String?
    @State private var successTick = 0

    /// 読み上げで知らせる結果の言葉
    private var resultText: String? {
        switch phase {
        case .finished(let text): return text
        case .unknown: return "提出できたか分かりません"
        case .editing, .preparing, .sending: return nil
        }
    }

    private var locked: Bool { SubmissionRules.isLocked(unlockAt: assignment.unlockAt, now: Date()) }
    private var names: [String] { PlainFileNaming.names(items.map(\.originalName)) }
    private var totalBytes: Int { items.reduce(0) { $0 + $1.source.byteCount } }
    private var busy: Bool { phase == .preparing || phase == .sending }
    private var room: Int { max(0, MultipartFormData.maxFiles - items.count) }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    destination
                    switch phase {
                    case .finished(let text): finished(text)
                    case .unknown: unknown
                    default: editor
                    }
                    if let message {
                        Text(message).font(.footnote).foregroundStyle(Theme.dangerRed)
                    }
                }
                .padding(16)
            }
            .background(Theme.bg)
            .navigationTitle("ファイルを提出")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("閉じる") { dismiss() }.disabled(busy)
                }
            }
            .safeAreaInset(edge: .bottom) {
                if phase == .editing || busy { submitBar }
            }
        }
        .modifier(SubmissionFeedback(success: successTick, failure: message, notice: resultText))
        .onAppear(perform: restoreUnconfirmed)
        // 選んだファイルを、下へのスワイプで失わないようにする
        .interactiveDismissDisabled(busy || phase == .unknown || (phase == .editing && !items.isEmpty))
        .fileImporter(isPresented: $importsFiles, allowedContentTypes: [.pdf, .image], allowsMultipleSelection: true) { result in
            importFiles(result)
        }
        .onChange(of: pickerItems) { _, picked in
            guard !picked.isEmpty else { return }
            Task { await importPhotos(picked) }
        }
        .sheet(isPresented: $scans) {
            DocumentScannerView { scanned in
                add(scanned.compactMap { image in
                    image.jpegData(compressionQuality: 0.9).map { Item(originalName: "スキャン", source: .photo($0)) }
                })
            }
        }
        .alert("この内容を提出しますか？", isPresented: $confirms) {
            Button("提出する") { Task { await submit() } }
            Button("やめる", role: .cancel) {}
        } message: {
            Text(confirmText)
        }
        .sheet(isPresented: $confirmsSchedule) {
            PDFPreviewSheet(
                files: prepared,
                headerTitle: "予約提出の確認",
                confirmMessage: "「\(assignment.title)」（\(assignment.courseName)）に、公開されたら自動で提出します。よろしいですか？",
                confirmButtonTitle: "この内容で自動提出を予約する",
                onConfirm: { Task { await createSchedule() } }
            )
        }
    }

    private var confirmText: String {
        var lines = ["「\(assignment.title)」", assignment.courseName, ""]
        lines += prepared.map(\.name)
        lines.append("")
        if SubmissionRules.isOverdue(dueAt: assignment.dueAt, now: Date()) { lines.append(SubmissionRules.overdueWarning) }
        lines.append("提出は取り消せません。出し直しはできます。")
        return lines.joined(separator: "\n")
    }

    private var destination: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("提出先").font(.footnote).foregroundStyle(Theme.muted)
            Text(assignment.title).font(.headline)
            Text(assignment.courseName).font(.subheadline).foregroundStyle(Theme.muted)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    @ViewBuilder
    private var editor: some View {
        ForEach(Array(items.enumerated()), id: \.element.id) { index, item in
            HStack(spacing: 10) {
                Image(systemName: icon(item.source))
                    .foregroundStyle(Theme.muted)
                VStack(alignment: .leading, spacing: 2) {
                    Text(index < names.count ? names[index] : item.originalName).font(.subheadline)
                    Text(Self.size(item.source.byteCount)).font(.caption).foregroundStyle(Theme.muted)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Button {
                    items.removeAll { $0.id == item.id }
                    message = nil
                } label: {
                    Image(systemName: "trash").frame(width: 44, height: 44)
                }
                .accessibilityLabel("\(index + 1)件目の\(item.originalName)を外す")
                .disabled(busy)
            }
            .card()
        }

        HStack(spacing: 8) {
            if model.services.isDemo {
                Button("見本のファイル") {
                    add([Item(originalName: "測量.pdf", source: .pdf(DemoServer.lessonPDF))])
                }
                Button("見本の写真") {
                    add([Item(originalName: "橋.png", source: .photo(DemoServer.sampleImage))])
                }
                Button("スキャン例") {
                    add([Item(originalName: "スキャン.pdf", source: .pdf(DemoServer.textbookPDF))])
                }
            } else {
                Button { importsFiles = true } label: {
                    Label("ファイル", systemImage: "folder").frame(maxWidth: .infinity)
                }
                PhotosPicker(
                    selection: $pickerItems,
                    maxSelectionCount: max(1, room),
                    selectionBehavior: .ordered,
                    matching: .images
                ) {
                    Label("写真", systemImage: "photo").frame(maxWidth: .infinity)
                }
                if DocumentScannerView.isSupported {
                    Button { scans = true } label: {
                        Label("スキャン", systemImage: "doc.viewfinder").frame(maxWidth: .infinity)
                    }
                }
            }
        }
        .buttonStyle(.kadaiSecondary)
        .disabled(busy || loadingPhotos || room == 0)

        if loadingPhotos {
            ProgressView("写真を読み込んでいます…").frame(maxWidth: .infinity)
        }
        Text("写真は1枚ずつ PDF にします。最大\(MultipartFormData.maxFiles)ファイル・合計20MB。提出を押すまで送りません。")
            .font(.footnote)
            .foregroundStyle(Theme.muted)
    }

    private var submitBar: some View {
        VStack(spacing: 6) {
            if !items.isEmpty {
                Text("\(items.count)件・\(Self.size(totalBytes))")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
            Button {
                Task { await prepare() }
            } label: {
                if busy {
                    ProgressView().frame(maxWidth: .infinity)
                } else {
                    Text(locked ? "公開されたら自動で提出する" : "Canvasに提出する").frame(maxWidth: .infinity)
                }
            }
            .buttonStyle(.kadaiPrimary)
            .controlSize(.large)
            .disabled(items.isEmpty || busy || loadingPhotos)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(Theme.bg)
    }

    private var unknown: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("提出できたか分かりません", systemImage: "exclamationmark.triangle.fill").font(.headline)
            Text("通信が途中で切れたか、サーバーで失敗しました。出し直す前に、提出状況を確認してください。")
                .font(.subheadline)
            Button {
                Task { await checkSubmission() }
            } label: {
                if checking {
                    ProgressView().frame(maxWidth: .infinity)
                } else {
                    Text("提出状況を確認する").frame(maxWidth: .infinity)
                }
            }
            .buttonStyle(.kadaiPrimary)
            .controlSize(.large)
            .disabled(checking)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    private func finished(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label(text, systemImage: "checkmark.circle.fill").font(.headline).foregroundStyle(Theme.accent)
            ForEach(prepared, id: \.name) { Text($0.name).font(.footnote).foregroundStyle(Theme.muted) }
            Button { dismiss() } label: { Text("閉じる").frame(maxWidth: .infinity) }
                .buttonStyle(.kadaiSecondary)
                .controlSize(.large)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    // MARK: - 選ぶ

    private func icon(_ source: UploadSource) -> String {
        if case .photo = source { return "photo" }
        return "doc.text"
    }

    private static func size(_ bytes: Int) -> String {
        ByteCountFormatter.string(fromByteCount: Int64(bytes), countStyle: .file)
    }

    private func add(_ added: [Item]) {
        guard !added.isEmpty else { return }
        message = added.count > room ? "ファイルは最大\(MultipartFormData.maxFiles)個までです" : nil
        items += added.prefix(room)
    }

    private func importFiles(_ result: Result<[URL], Error>) {
        guard case .success(let urls) = result else {
            message = "ファイルを開けませんでした"
            return
        }
        var added: [Item] = []
        var failed: [String] = []
        for url in urls {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            let isPDF = url.pathExtension.lowercased() == "pdf"
            let size = (try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            // PDF は小さくできないので、上限を超えるものは読み込まない
            guard !(isPDF && size > MultipartFormData.maxTotalBytes), let data = try? Data(contentsOf: url) else {
                failed.append(url.lastPathComponent)
                continue
            }
            if data.starts(with: Data("%PDF-".utf8)) {
                added.append(Item(originalName: url.lastPathComponent, source: .pdf(data)))
            } else if !isPDF, UIImage(data: data) != nil {
                added.append(Item(originalName: url.lastPathComponent, source: .photo(data)))
            } else {
                failed.append(url.lastPathComponent)
            }
        }
        add(added)
        if !failed.isEmpty { message = "追加できませんでした：\(failed.joined(separator: "、"))" }
    }

    private func importPhotos(_ picked: [PhotosPickerItem]) async {
        loadingPhotos = true
        defer {
            loadingPhotos = false
            pickerItems = []
        }
        var added: [Item] = []
        for item in picked {
            if let data = try? await item.loadTransferable(type: Data.self), UIImage(data: data) != nil {
                added.append(Item(originalName: "写真", source: .photo(data)))
            }
        }
        // 一部だけ追加すると、抜けたまま提出してしまう
        guard added.count == picked.count else {
            message = "写真を\(picked.count - added.count)枚読み込めませんでした。電波の良い所で、もう一度選んでください。"
            return
        }
        add(added)
    }

    // MARK: - 提出

    private func prepare() async {
        let sources = items.map(\.source)
        let fileNames = names
        phase = .preparing
        message = nil
        do {
            prepared = try await Task.detached(priority: .userInitiated) {
                try UploadBuilder.build(sources, names: fileNames)
            }.value
            phase = .editing
            if locked { confirmsSchedule = true } else { confirms = true }
        } catch {
            phase = .editing
            message = UserMessage.text(for: error)
        }
    }

    private func submit() async {
        guard let api = model.services.api() else { return }
        phase = .sending
        sentAt = Date()
        do {
            let result = try await api.submitAssignmentPDFs(assignmentId: assignment.id, files: prepared)
            phase = .finished("\(result.submittedFiles)ファイルを提出しました")
            successTick += 1
            onSubmitted()
        } catch SubmissionAPIError.unauthorized {
            model.handleUnauthorized()
        } catch let e as SubmissionAPIError where e.mayHaveBeenSubmitted {
            UnconfirmedSubmission(sentAt: sentAt, sizes: prepared.map(\.data.count)).save(assignmentId: assignment.id)
            phase = .unknown
            message = e.errorDescription
        } catch {
            phase = .editing
            message = UserMessage.text(for: error)
        }
    }

    private func restoreUnconfirmed() {
        guard let saved = UnconfirmedSubmission.load(assignmentId: assignment.id) else { return }
        sentAt = saved.sentAt
        phase = .unknown
    }

    private func checkSubmission() async {
        guard let api = model.services.api() else { return }
        checking = true
        defer { checking = false }
        do {
            let s = try await api.fetchMySubmission(assignmentId: assignment.id)
            let sizes = UnconfirmedSubmission.load(assignmentId: assignment.id)?.sizes ?? []
            let outcome = s.check(sentAt: sentAt, sizes: sizes)
            UnconfirmedSubmission.clear(assignmentId: assignment.id)
            switch outcome {
            case .arrived:
                phase = .finished("提出されていました")
                message = nil
                successTick += 1
                onSubmitted()
            case .notArrived:
                phase = .editing
                message = "今の提出は届いていませんでした。もう一度提出できます。"
            case .unreadable:
                message = "Canvas の提出状況を読めませんでした。Canvas で確認してください。"
                phase = .editing
            }
        } catch SubmissionAPIError.unauthorized {
            model.handleUnauthorized()
        } catch {
            message = "まだ確認できません。電波の良い所で、もう一度押してください。"
        }
    }

    private func createSchedule() async {
        guard let api = model.services.api() else { return }
        phase = .sending
        do {
            _ = try await api.createSchedule(assignmentId: assignment.id, files: prepared)
            phase = .finished("自動提出を予約しました")
            successTick += 1
            onSubmitted()
        } catch SubmissionAPIError.unauthorized {
            model.handleUnauthorized()
        } catch {
            phase = .editing
            message = UserMessage.text(for: error)
        }
    }
}
