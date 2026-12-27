import PhotosUI
import SwiftUI
import UIKit
import KadaiCore

struct SubmissionStudioCard: View {
    let assignment: LocalAssignment
    let kind: SubmissionKind
    /// Canvas に直接出せる人か（連携済み・運用者）。閉じている時の主ボタンの文言と強さに使う
    let submitsDirectly: Bool
    let onSubmitted: () -> Void

    @EnvironmentObject private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase

    @State private var open = false
    @State private var studentNumber = StudentNumberStore.shared.load()
    @State private var images: [UIImage] = []
    @State private var pickerItems: [PhotosPickerItem] = []
    @State private var pdfs: [PDFUploadFile] = []

    @State private var building = false
    @State private var submitting = false
    @State private var scheduling = false
    @State private var submittedThisSet = false
    /// 応答が返らず、届いたか分からない提出を送った時刻。確かめるまで出し直せない（二重提出を防ぐ）
    @State private var unconfirmedSince: Date?
    @State private var checking = false

    @State private var directMode: DirectMode = .checking
    @State private var schedule: ScheduleState?
    @State private var errorMessage: String?
    @State private var noticeMessage: String?
    @State private var successTick = 0

    @State private var showScanner = false
    @State private var showPreview = false
    @State private var showScheduleConfirmPreview = false
    @State private var showShareSheet = false
    @State private var showSubmitConfirm = false
    @State private var showCancelScheduleConfirm = false

    enum DirectMode { case checking, direct, share, error }

    private var now: Date { Date() }
    private var limit: Int { SubmissionNaming.maxPhotos(kind) }
    private var validNumber: Bool { SubmissionNaming.isStudentNumber(studentNumber) }
    private var locked: Bool {
        guard let u = assignment.unlockAt else { return false }
        return u > now
    }
    private var entryTitle: String {
        if !submitsDirectly { return "提出用PDFを作る" }
        if locked { return "公開されたら提出する" }
        return assignment.status == .done ? "もう一度提出する" : "提出する"
    }
    private var fileNames: [String] {
        guard validNumber, !images.isEmpty else { return [] }
        return SubmissionNaming.buildPDFFileNames(studentNumber: studentNumber, kind: kind, count: images.count)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            // 予約中・失敗などの状態は、開かなくても見えるようにする
            if let sched = schedule, sched.status != .none, sched.status != .cancelled {
                scheduleStatusBox(sched)
            }
            if open {
                VStack(alignment: .leading, spacing: 12) {
                    HStack {
                        Text(entryTitle).font(.headline)
                        Spacer()
                        Button {
                            withAnimation(Motion.quick) { open = false }
                        } label: {
                            Text("閉じる")
                                .font(.subheadline)
                                .frame(minWidth: 44, minHeight: 44)
                                .contentShape(Rectangle())
                        }
                    }
                    studioContent
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .card()
            } else {
                Button {
                    withAnimation(Motion.quick) { open = true }
                } label: {
                    Text(entryTitle).frame(maxWidth: .infinity)
                }
                .prominent(submitsDirectly && assignment.status != .done && schedule?.status.isActive != true)
                .controlSize(.large)
                Text("写真を選ぶと、決められたファイル名のPDFにします。")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .modifier(SubmissionFeedback(success: successTick, failure: errorMessage, notice: noticeMessage))
        .task(id: assignment.id) {
            await loadSchedule()
        }
        .onChange(of: open) { _, isOpen in
            if isOpen {
                Task { await checkDirectMode() }
            }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active {
                Task { await loadSchedule() }
            }
        }
        .onChange(of: pickerItems) { _, items in
            guard !items.isEmpty else { return }
            Task { await importPickedPhotos(items) }
        }
        .sheet(isPresented: $showScanner) {
            DocumentScannerView { scanned in
                appendImages(scanned)
            }
            .ignoresSafeArea()
        }
        .sheet(isPresented: $showPreview) {
            PDFPreviewSheet(files: pdfs)
        }
        .sheet(isPresented: $showScheduleConfirmPreview) {
            PDFPreviewSheet(
                files: pdfs,
                headerTitle: "予約提出の確認",
                confirmMessage: "この内容で \(unlockTimeText()) に自動で提出します。よろしいですか？",
                confirmButtonTitle: "この内容で自動提出を予約する",
                onConfirm: {
                    Task { await createSchedule() }
                }
            )
        }
        .sheet(isPresented: $showShareSheet) {
            ShareSheetView(files: pdfs) {
                noticeMessage = "共有シートを閉じました"
            }
        }
        .alert("Canvas に提出しますか？", isPresented: $showSubmitConfirm) {
            Button("提出する", role: .destructive) {
                Task { await submitDirectly() }
            }
            Button("キャンセル", role: .cancel) {}
        } message: {
            Text("\(assignment.title)\n" + pdfs.map(\.name).joined(separator: "\n"))
        }
        .alert("自動提出の予約を取り消しますか？", isPresented: $showCancelScheduleConfirm) {
            Button("予約を取り消す", role: .destructive) {
                Task { await cancelSchedule() }
            }
            Button("戻る", role: .cancel) {}
        } message: {
            Text("預けている PDF はすぐに削除されます。")
        }
    }

    @ViewBuilder
    private var studioContent: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("写真・PDF・学生番号は端末内だけで扱い、提出時以外はサーバーに送りません。")
                .font(.caption)
                .foregroundStyle(Theme.muted)

            VStack(alignment: .leading, spacing: 4) {
                Text("学生番号（下5桁・半角数字）")
                    .font(.subheadline.weight(.semibold))
                TextField("例: 31356", text: $studentNumber)
                    .keyboardType(.numberPad)
                    .textFieldStyle(.roundedBorder)
                    .accessibilityLabel("学生番号（下5桁）")
                    .onChange(of: studentNumber) { _, newValue in
                        let digitsOnly = String(newValue.filter(\.isASCII).filter(\.isNumber).prefix(5))
                        if digitsOnly != newValue {
                            studentNumber = digitsOnly
                        }
                        if SubmissionNaming.isStudentNumber(digitsOnly) {
                            StudentNumberStore.shared.save(digitsOnly)
                        }
                        resetGeneratedPDFs()
                    }
                if !studentNumber.isEmpty && !validNumber {
                    Text("5桁の半角数字を入力してください").font(.caption).foregroundStyle(Theme.dangerRed)
                }
            }

            HStack(spacing: 10) {
                if DocumentScannerView.isSupported {
                    Button {
                        showScanner = true
                    } label: {
                        Label("書類スキャン", systemImage: "doc.viewfinder.fill")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.kadaiSecondary)
                    .disabled(images.count >= limit && limit > 1)
                }

                let remainingSlots = limit == 1 ? 1 : max(1, limit - images.count)
                PhotosPicker(
                    selection: $pickerItems,
                    maxSelectionCount: remainingSlots,
                    matching: .images,
                    photoLibrary: .shared()
                ) {
                    Label(limit == 1 ? "写真を選ぶ" : "写真を追加", systemImage: "photo.on.rectangle")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.kadaiSecondary)
                .disabled(images.count >= limit && limit > 1)
            }

            if !images.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    Text("選択した写真（\(images.count) / \(limit) 枚）")
                        .font(.subheadline.weight(.semibold))

                    ForEach(Array(images.enumerated()), id: \.offset) { idx, img in
                        HStack(spacing: 10) {
                            Image(uiImage: img)
                                .resizable()
                                .scaledToFill()
                                .frame(width: 48, height: 60)
                                .clipShape(RoundedRectangle(cornerRadius: Theme.tagRadius, style: .continuous))

                            VStack(alignment: .leading, spacing: 2) {
                                Text("\(idx + 1)枚目")
                                    .font(.caption.weight(.semibold))
                                if idx < fileNames.count {
                                    Text(fileNames[idx])
                                        .font(.system(.caption2, design: .monospaced))
                                        .foregroundStyle(Theme.muted)
                                        .lineLimit(2)
                                } else {
                                    Text("学生番号を入力するとファイル名が出ます")
                                        .font(.caption2)
                                        .foregroundStyle(Theme.muted)
                                }
                            }
                            Spacer()

                            if limit > 1 {
                                Button {
                                    moveImage(at: idx, offset: -1)
                                } label: {
                                    Image(systemName: "arrow.up").frame(width: 44, height: 44).contentShape(Rectangle())
                                }
                                .disabled(idx == 0)

                                Button {
                                    moveImage(at: idx, offset: 1)
                                } label: {
                                    Image(systemName: "arrow.down").frame(width: 44, height: 44).contentShape(Rectangle())
                                }
                                .disabled(idx == images.count - 1)
                            }

                            Button(role: .destructive) {
                                removeImage(at: idx)
                            } label: {
                                Image(systemName: "trash").frame(width: 44, height: 44).contentShape(Rectangle())
                            }
                        }
                        .buttonStyle(.borderless)
                        .padding(8)
                        .background(Theme.bg)
                        .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))
                    }
                }
            }

            Button {
                Task { await generatePDFs() }
            } label: {
                if building {
                    ProgressView().frame(maxWidth: .infinity)
                } else {
                    Label("① PDF を作る", systemImage: "doc.badge.plus").frame(maxWidth: .infinity)
                }
            }
            .buttonStyle(.kadaiPrimary)
            .controlSize(.large)
            .disabled(building || images.isEmpty || !validNumber)

            if !pdfs.isEmpty {
                VStack(alignment: .leading, spacing: 10) {
                    Button {
                        showPreview = true
                    } label: {
                        Label("作った PDF をプレビュー（\(pdfs.count)件）", systemImage: "eye")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.kadaiSecondary)

                    submissionActionArea
                }
            }

            if unconfirmedSince != nil { unconfirmedBox }

            if let errorMessage {
                Text(errorMessage)
                    .font(.footnote)
                    .foregroundStyle(Theme.dangerRed)
            }
            if let noticeMessage {
                Text(noticeMessage)
                    .font(.footnote)
                    .foregroundStyle(Theme.accent)
            }
        }
        .padding(.top, 4)
    }

    private var unconfirmedBox: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("提出できたか分かりません。出し直す前に、提出状況を確認してください。")
                .font(.footnote.weight(.semibold))
            Button {
                Task { await checkSubmission() }
            } label: {
                if checking {
                    ProgressView().frame(maxWidth: .infinity)
                } else {
                    Text("提出状況を確認する").frame(maxWidth: .infinity)
                }
            }
            .buttonStyle(.kadaiSecondary)
            .disabled(checking)
        }
    }

    @ViewBuilder
    private func scheduleStatusBox(_ sched: ScheduleState) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            switch sched.status {
            case .pending:
                let when = sched.submitAt.map {
                    let p = JSTFormat.dueParts($0)
                    return "\(p.date)(\(p.weekday)) \(p.time)"
                } ?? "公開時刻"
                Label("予約中：\(when) に自動で提出します", systemImage: "clock.badge.checkmark")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.accent)
            case .submitting:
                Label("公開時刻になったため自動提出を実行中です…", systemImage: "arrow.triangle.2.circlepath")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.accent)
            case .done:
                Label("予約していた PDF を自動提出しました", systemImage: "checkmark.seal.fill")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.accent)
            case .failed:
                Label("自動提出できませんでした（\(sched.lastError ?? "Canvas を確認してください")）", systemImage: "exclamationmark.triangle.fill")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.dangerRed)
            case .cancelled:
                Label("前回の予約は取り消されました", systemImage: "xmark.circle")
                    .font(.subheadline)
                    .foregroundStyle(Theme.muted)
            case .none:
                EmptyView()
            }

            if !sched.fileNames.isEmpty {
                ForEach(sched.fileNames, id: \.self) { name in
                    Text(name).font(.system(.caption2, design: .monospaced)).foregroundStyle(Theme.muted)
                }
            }

            if sched.status == .pending {
                Button(role: .destructive) {
                    showCancelScheduleConfirm = true
                } label: {
                    if scheduling {
                        ProgressView()
                    } else {
                        Text("予約を取り消す")
                    }
                }
                .buttonStyle(.kadaiSecondary)
                .disabled(scheduling)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    @ViewBuilder
    private var submissionActionArea: some View {
        switch directMode {
        case .checking:
            HStack(spacing: 8) {
                ProgressView()
                Text("提出方法を確認しています…").font(.footnote).foregroundStyle(Theme.muted)
            }
        case .error:
            VStack(alignment: .leading, spacing: 6) {
                Text("Canvas 連携の状態を確認できませんでした（オフラインの可能性があります）")
                    .font(.caption.weight(.semibold))
                HStack(spacing: 8) {
                    Button("もう一度確認") {
                        Task { await checkDirectMode() }
                    }
                    .buttonStyle(.kadaiSecondary)

                    Button("共有メニューで出す") {
                        showShareSheet = true
                    }
                    .buttonStyle(.kadaiSecondary)
                }
            }
        case .share:
            Button {
                showShareSheet = true
            } label: {
                Label("② 共有して Canvas で提出", systemImage: "square.and.arrow.up")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.kadaiPrimary)
            .tint(Theme.accent)
            .controlSize(.large)
        case .direct:
            if locked {
                let alreadyActive = schedule?.status.isActive == true
                Button {
                    showScheduleConfirmPreview = true
                } label: {
                    if scheduling {
                        ProgressView().frame(maxWidth: .infinity)
                    } else {
                        Label("② 解放されたら自動で提出する", systemImage: "clock.arrow.circlepath")
                            .frame(maxWidth: .infinity)
                    }
                }
                .buttonStyle(.kadaiPrimary)
                .tint(Theme.accent)
                .controlSize(.large)
                .disabled(scheduling || alreadyActive)
                if alreadyActive {
                    Text("すでに予約中です。作り直す場合は上の「予約を取り消す」を先に押してください。")
                        .font(.caption)
                        .foregroundStyle(Theme.muted)
                }
            } else {
                Button {
                    showSubmitConfirm = true
                } label: {
                    if submitting {
                        ProgressView().frame(maxWidth: .infinity)
                    } else {
                        Label(
                            submittedThisSet ? "提出済み（出し直す場合は写真を選び直してください）" : "② Canvas に提出する",
                            systemImage: submittedThisSet ? "checkmark.circle.fill" : "paperplane.fill"
                        )
                        .frame(maxWidth: .infinity)
                    }
                }
                .buttonStyle(.kadaiPrimary)
                .controlSize(.large)
                .disabled(submitting || submittedThisSet || unconfirmedSince != nil)
            }
        }
    }

    // MARK: - 操作

    private func resetGeneratedPDFs() {
        pdfs = []
        submittedThisSet = false
        errorMessage = nil
        noticeMessage = nil
    }

    private func checkSubmission() async {
        guard let sentAt = unconfirmedSince, let api = model.services.api() else { return }
        checking = true
        defer { checking = false }
        do {
            let submission = try await api.fetchMySubmission(assignmentId: assignment.id)
            errorMessage = nil
            switch submission.check(sentAt: sentAt) {
            case .arrived:
                unconfirmedSince = nil
                submittedThisSet = true
                noticeMessage = "提出されていました"
                successTick += 1
                onSubmitted()
            case .notArrived:
                unconfirmedSince = nil
                noticeMessage = "今の提出は届いていませんでした。もう一度提出できます。"
            case .unreadable:
                errorMessage = "提出状況を読めませんでした。Canvas で確認してください。"
            }
        } catch let e as KadaiAPIError where e == .unauthorized {
            model.handleUnauthorized()
        } catch {
            errorMessage = "まだ確認できません。電波の良い所で、もう一度押してください。"
        }
    }

    private func appendImages(_ added: [UIImage]) {
        guard !added.isEmpty else { return }
        if limit == 1 {
            images = Array(added.prefix(1))
        } else {
            images = Array((images + added).prefix(limit))
        }
        resetGeneratedPDFs()
    }

    private func moveImage(at index: Int, offset: Int) {
        let dest = index + offset
        guard images.indices.contains(index), images.indices.contains(dest) else { return }
        images.swapAt(index, dest)
        resetGeneratedPDFs()
    }

    private func removeImage(at index: Int) {
        guard images.indices.contains(index) else { return }
        images.remove(at: index)
        resetGeneratedPDFs()
    }

    private func importPickedPhotos(_ items: [PhotosPickerItem]) async {
        var loaded: [UIImage] = []
        for item in items {
            if let data = try? await item.loadTransferable(type: Data.self),
               let img = UIImage(data: data) {
                loaded.append(img)
            }
        }
        pickerItems = []
        appendImages(loaded)
    }

    private func generatePDFs() async {
        guard validNumber, !images.isEmpty else { return }
        building = true
        errorMessage = nil
        noticeMessage = nil
        defer { building = false }

        StudentNumberStore.shared.save(studentNumber)
        let names = fileNames
        let sourceImages = images

        do {
            let built = try await Task.detached(priority: .userInitiated) {
                try SubmissionPDFBuilder.buildPDFs(from: sourceImages, fileNames: names)
            }.value
            pdfs = built
            submittedThisSet = false
            noticeMessage = "\(built.count) 件の PDF を作りました"
        } catch {
            errorMessage = UserMessage.text(for: error)
        }
    }

    private func checkDirectMode() async {
        guard let api = model.services.api() else {
            directMode = .error
            return
        }
        directMode = .checking
        do {
            let link = try await api.fetchCanvasLink()
            directMode = link.canSubmitDirectly ? .direct : .share
        } catch SubmissionAPIError.unauthorized {
            model.handleUnauthorized()
        } catch {
            directMode = .error
        }
    }

    private func loadSchedule() async {
        guard assignment.unlockAt != nil, let api = model.services.api() else { return }
        if let s = try? await api.fetchSchedule(assignmentId: assignment.id) {
            schedule = s
        }
    }

    private func submitDirectly() async {
        guard !pdfs.isEmpty, !submittedThisSet, let api = model.services.api() else { return }
        submitting = true
        errorMessage = nil
        noticeMessage = nil
        defer { submitting = false }
        let sentAt = Date()

        do {
            let result = try await api.submitAssignmentPDFs(assignmentId: assignment.id, files: pdfs)
            submittedThisSet = true
            noticeMessage = "Canvas に \(result.submittedFiles) ファイルを提出しました"
            successTick += 1
            onSubmitted()
        } catch SubmissionAPIError.unauthorized {
            model.handleUnauthorized()
        } catch let e as SubmissionAPIError where e.mayHaveBeenSubmitted {
            unconfirmedSince = sentAt
            errorMessage = e.errorDescription
        } catch {
            errorMessage = UserMessage.text(for: error)
        }
    }

    private func createSchedule() async {
        guard !pdfs.isEmpty, let api = model.services.api() else { return }
        scheduling = true
        errorMessage = nil
        noticeMessage = nil
        defer { scheduling = false }

        do {
            let s = try await api.createSchedule(assignmentId: assignment.id, files: pdfs)
            schedule = s
            noticeMessage = "自動提出を予約しました"
            successTick += 1
            onSubmitted()
        } catch SubmissionAPIError.unauthorized {
            model.handleUnauthorized()
        } catch {
            errorMessage = UserMessage.text(for: error)
        }
    }

    private func cancelSchedule() async {
        guard let api = model.services.api() else { return }
        scheduling = true
        errorMessage = nil
        noticeMessage = nil
        defer { scheduling = false }

        do {
            let s = try await api.cancelSchedule(assignmentId: assignment.id)
            schedule = s
            noticeMessage = "予約を取り消しました"
            onSubmitted()
        } catch SubmissionAPIError.unauthorized {
            model.handleUnauthorized()
        } catch {
            errorMessage = UserMessage.text(for: error)
        }
    }

    private func unlockTimeText() -> String {
        guard let u = assignment.unlockAt else { return "公開時刻" }
        let p = JSTFormat.dueParts(u.addingTimeInterval(5))
        return "\(p.date)(\(p.weekday)) \(p.time)"
    }
}
