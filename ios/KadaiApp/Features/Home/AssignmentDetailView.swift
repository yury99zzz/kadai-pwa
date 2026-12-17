import SwiftUI
import KadaiCore

struct AssignmentDetailView: View {
    let assignmentId: String
    @EnvironmentObject private var model: AppModel
    @State private var submission: MySubmission?
    @State private var submissionState: LoadState = .idle
    @State private var web: WebTarget?
    @State private var opening = false

    enum LoadState { case idle, loading, failed }

    private var assignment: LocalAssignment? {
        model.assignments.first { $0.id == assignmentId }
    }

    var body: some View {
        ScrollView {
            if let a = assignment {
                VStack(alignment: .leading, spacing: 12) {
                    header(a)
                    actions(a)
                    if let subKind = SubmissionNaming.parseSubmission(courseName: a.courseName, title: a.title, type: a.type) {
                        SubmissionStudioCard(assignment: a, kind: subKind) {
                            Task {
                                await model.sync()
                                await loadSubmission()
                            }
                        }
                    }
                    if !a.formUrls.isEmpty { forms(a) }
                    if model.canvasLinked || model.me?.isAdmin == true { submissionCard }
                    description(a)
                }
                .padding(16)
            } else {
                ContentUnavailableView("課題が見つかりません", systemImage: "questionmark.folder")
                    .padding(.top, 60)
            }
        }
        .background(Theme.bg)
        .navigationTitle("課題の詳細")
        .navigationBarTitleDisplayMode(.inline)
        .sheet(item: $web) { target in
            SafariView(url: target.url).ignoresSafeArea()
        }
        .task(id: assignmentId) { await loadSubmission() }
        .sensoryFeedback(.success, trigger: model.feedbackTick)
    }

    // MARK: - 部品

    private func header(_ a: LocalAssignment) -> some View {
        let now = Date()
        return VStack(alignment: .leading, spacing: 8) {
            Text(a.title).font(.title3.weight(.bold))
            Text(a.courseName).font(.subheadline).foregroundStyle(.secondary)
            Divider()
            if let due = a.dueAt {
                let p = JSTFormat.dueParts(due)
                Text("締切 \(p.date)(\(p.weekday)) \(p.time)").font(.headline).monospacedDigit()
                Text(JSTFormat.remainingText(due, now: now))
                    .font(.subheadline)
                    .foregroundStyle(Theme.color(for: Urgency.of(dueAt: due, now: now)))
            } else {
                Text("締切なし").font(.headline)
            }
            if let u = a.unlockAt, u > now {
                let p = JSTFormat.dueParts(u)
                Text("公開 \(p.date)(\(p.weekday)) \(p.time)").font(.subheadline).foregroundStyle(.secondary)
            }
            if a.doneSource == "canvas" {
                Label("Canvasで提出済み", systemImage: "checkmark.seal.fill").foregroundStyle(.green).font(.subheadline)
            }
            if a.mismatch {
                Label("手で提出済みにしましたが、Canvasでは未提出のままです", systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(Theme.warningAmber).font(.subheadline)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    private func actions(_ a: LocalAssignment) -> some View {
        VStack(spacing: 10) {
            Button {
                Task { await model.perform(a.status == .done ? .undone : .done, assignmentId: a.id) }
            } label: {
                Label(a.status == .done ? "未提出に戻す" : "提出済みにする",
                      systemImage: a.status == .done ? "arrow.uturn.backward" : "checkmark.circle.fill")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)

            HStack(spacing: 10) {
                Button {
                    Task { await openInCanvas(a) }
                } label: {
                    Label(opening ? "開いています…" : "Canvasで開く", systemImage: "safari").frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .disabled(opening || (a.htmlUrl == nil && !model.canvasLinked))

                Button {
                    Task { await model.perform(a.status == .muted ? .unmute : .mute, assignmentId: a.id) }
                } label: {
                    Label(a.status == .muted ? "ミュート解除" : "ミュート", systemImage: a.status == .muted ? "bell" : "bell.slash")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }
            .controlSize(.regular)
        }
    }

    private func forms(_ a: LocalAssignment) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("提出フォーム").font(.headline)
            ForEach(a.formUrls, id: \.self) { s in
                if let url = URL(string: s) {
                    Link(destination: url) {
                        Label(Self.formLabel(s), systemImage: "square.and.pencil").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(Theme.accent)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    private static func formLabel(_ s: String) -> String {
        if s.contains("forms.office.com") || s.contains("forms.microsoft.com") { return "Microsoft Forms を開く" }
        if s.contains("docs.google.com/forms") || s.contains("forms.gle") { return "Google フォームを開く" }
        return "フォームを開く"
    }

    private var submissionCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Canvasでの提出").font(.headline)
            switch submissionState {
            case .loading, .idle:
                ProgressView()
            case .failed:
                Text("取得できませんでした（オフラインかもしれません）").font(.subheadline).foregroundStyle(.secondary)
            }
            if let s = submission {
                if !s.available {
                    Text("まだ提出がないか、Canvasから見られません").font(.subheadline).foregroundStyle(.secondary)
                } else {
                    if let at = s.submittedAt {
                        let p = JSTFormat.dueParts(at)
                        Text("提出日時 \(p.date)(\(p.weekday)) \(p.time)").font(.subheadline).monospacedDigit()
                    }
                    if let n = s.attempt { Text("試行 \(n) 回目").font(.subheadline).foregroundStyle(.secondary) }
                    ForEach(s.files, id: \.name) { f in
                        Text(f.name).font(.system(.footnote, design: .monospaced)).textSelection(.enabled)
                    }
                    if let score = s.score { Text("得点 \(Self.scoreText(score))").font(.subheadline.weight(.semibold)) }
                    else if let g = s.grade { Text("評価 \(g)").font(.subheadline.weight(.semibold)) }
                    ForEach(Array(s.comments.suffix(5).enumerated()), id: \.offset) { _, c in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(c.author).font(.caption.weight(.semibold))
                            Text(c.comment).font(.subheadline)
                        }
                        .padding(8)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(Theme.bg)
                        .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    private static func scoreText(_ v: Double) -> String {
        v == v.rounded() ? String(Int(v)) : String(v)
    }

    @ViewBuilder
    private func description(_ a: LocalAssignment) -> some View {
        let blocks = HTMLText.parse(a.descriptionHtml ?? "")
        if !blocks.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text("説明").font(.headline)
                ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                    blockView(block)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .card()
        }
    }

    @ViewBuilder
    private func blockView(_ block: HTMLBlock) -> some View {
        switch block {
        case .heading(let level, let spans):
            Text(Self.attributed(spans)).font(level <= 2 ? .title3.bold() : .headline)
        case .paragraph(let spans):
            Text(Self.attributed(spans)).font(.body)
        case .listItem(let marker, let spans):
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(marker).font(.body)
                Text(Self.attributed(spans)).font(.body)
            }
        }
    }

    static func attributed(_ spans: [HTMLSpan]) -> AttributedString {
        var out = AttributedString()
        for s in spans {
            var a = AttributedString(s.text)
            var intent: InlinePresentationIntent = []
            if s.bold { intent.insert(.stronglyEmphasized) }
            if s.italic { intent.insert(.emphasized) }
            if !intent.isEmpty { a.inlinePresentationIntent = intent }
            if let l = s.link, let u = URL(string: l) { a.link = u }
            out += a
        }
        return out
    }

    // MARK: - 通信

    private func loadSubmission() async {
        guard (model.canvasLinked || model.me?.isAdmin == true), let api = model.services.api() else { return }
        submissionState = .loading
        do {
            submission = try await api.fetchMySubmission(assignmentId: assignmentId)
            submissionState = .idle
        } catch let e as KadaiAPIError where e == .unauthorized {
            model.handleUnauthorized()
        } catch {
            submissionState = .failed
        }
    }

    private func openInCanvas(_ a: LocalAssignment) async {
        opening = true
        defer { opening = false }
        // 連携済みなら 1 回限りのログイン済みリンクで開く。取れなければ通常の URL にする
        if model.canvasLinked, let api = model.services.api(),
           let url = try? await api.canvasOpenURL(assignmentId: a.id) {
            web = WebTarget(url: url)
            return
        }
        if let s = a.htmlUrl, let url = URL(string: s) { web = WebTarget(url: url) }
    }
}
