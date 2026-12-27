import SwiftUI
import UIKit
import KadaiCore

struct AssignmentDetailView: View {
    let assignmentId: String
    @EnvironmentObject private var model: AppModel
    @State private var submission: MySubmission?
    @State private var submissionState: LoadState = .idle
    @State private var web: WebTarget?
    @State private var opening = false
    @State private var takingQuiz = false
    @State private var countingDown = false
    @State private var countdownProblem: CountdownStart?
    /// この小テストがアプリ内で受けられるか。分かるまでは nil
    @State private var quizInApp: Bool?
    @State private var materialsCourse: CourseInfo?
    /// 説明の HTML を解析した結果。画面を描き直すたびに解析しない
    @State private var descriptionCache = DescriptionCache()
    /// 本文の題名が上へ隠れたら、上の帯に題名を出す
    @State private var titleScrolledAway = false

    enum LoadState { case idle, loading, failed }

    private var assignment: LocalAssignment? {
        model.assignments.first { $0.id == assignmentId }
    }

    var body: some View {
        ScrollView {
            if let a = assignment {
                // いちばん知りたい「あとどれくらいか」を先に大きく出し、すぐ下に提出の操作を置く
                VStack(alignment: .leading, spacing: 16) {
                    // 開いたままでも、残り時間が古くならないように描き直す
                    TimelineView(.everyMinute) { context in
                        header(a, now: context.date)
                    }
                    if acceptsFiles(a) {
                        FileSubmissionEntry(assignment: a) {
                            Task {
                                await model.sync()
                                await loadSubmission()
                            }
                        }
                    }
                    if let subKind = submissionKind(a) {
                        SubmissionStudioCard(assignment: a, kind: subKind, submitsDirectly: canSubmitDirectly) {
                            Task {
                                await model.sync()
                                await loadSubmission()
                            }
                        }
                    }
                    if let kind = a.quizKind, kind == "new" || kind == "classic" {
                        QuizCard(assignmentId: a.id, quizKind: kind, inApp: $quizInApp) { takingQuiz = true }
                    }
                    actions(a)
                    materialsButton(a)
                    // 提出したあとは「何を出したか」を説明より先に、まだの時は説明を先に出す
                    if a.status == .done && canSubmitDirectly { submissionCard }
                    description(a)
                    if a.status != .done && canSubmitDirectly { submissionCard }
                }
                .padding(16)
            } else {
                ContentUnavailableView("課題が見つかりません", systemImage: "questionmark.folder")
                    .padding(.top, 60)
            }
        }
        .background(Theme.bg)
        .onScrollGeometryChange(for: Bool.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top > 56
        } action: { _, away in
            titleScrolledAway = away
        }
        .navigationTitle(barTitle)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if let a = assignment {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        moreActions(a)
                    } label: {
                        Image(systemName: "ellipsis")
                    }
                    .accessibilityLabel("その他の操作")
                }
            }
        }
        .sheet(item: $web) { target in
            SafariView(url: target.url).ignoresSafeArea()
        }
        .sheet(isPresented: materialsPresented) {
            if let course = materialsCourse {
                CourseMaterialsScreen(courseId: course.id, title: course.name)
            }
        }
        .fullScreenCover(isPresented: $takingQuiz) {
            if let a = assignment { QuizTakeView(assignment: a, app: model) }
        }
        // 開いた後に Canvas との連携が分かった時（通知から起動した直後など）も、読み直す
        .task(id: "\(assignmentId)|\(canSubmitDirectly)") { await loadSubmission() }
        .task(id: "upload|\(assignmentId)|\(canSubmitDirectly)") { await loadAcceptsUpload() }
        .onAppear { countingDown = DeadlineActivity.isShowing(assignmentId) }
        .modifier(CountdownProblemAlert(problem: $countdownProblem))
        .sensoryFeedback(.success, trigger: model.feedbackTick)
        .sensoryFeedback(.impact(weight: .light), trigger: model.impactTick)
        .sensoryFeedback(.error, trigger: model.errorTick)
    }

    /// 上の帯には授業名を出し、本文の題名が隠れたら課題名に替える
    private var barTitle: String {
        guard let a = assignment else { return "" }
        return titleScrolledAway ? a.title : CalendarDates.shortName(a.courseName)
    }

    // MARK: - 部品

    /// たまに使う操作は右上のメニューに置き、説明を上に保つ
    @ViewBuilder
    private func moreActions(_ a: LocalAssignment) -> some View {
        Button {
            Task { await model.perform(a.status == .muted ? .unmute : .mute, assignmentId: a.id) }
        } label: {
            Label(a.status == .muted ? "ミュートを外す" : "ミュートする", systemImage: a.status == .muted ? "bell" : "bell.slash")
        }
        // ロック画面の表示は8時間で打ち切られるので、締切が近い時だけ出す
        if DeadlineActivity.isSupported, a.status == .pending,
           countingDown || DeadlineCountdown.canStart(due: a.dueAt, now: Date()) {
            Button {
                if countingDown {
                    countingDown = false
                    Task { await DeadlineActivity.end(a.id) }
                } else {
                    let result = DeadlineActivity.start(a)
                    countingDown = result == .shown
                    if result != .shown { countdownProblem = result }
                }
            } label: {
                Label(countingDown ? "ロック画面のカウントダウンを消す" : "ロック画面にカウントダウンを出す", systemImage: "timer")
            }
        }
    }

    private var canSubmitDirectly: Bool { model.canvasLinked || model.me?.isAdmin == true }

    /// 名前の決まりがない授業で、Canvas がファイルの提出を受け付ける課題
    private func acceptsFiles(_ a: LocalAssignment) -> Bool {
        canSubmitDirectly && submissionKind(a) == nil && model.uploadable[a.id] == true
    }

    private func submissionKind(_ a: LocalAssignment) -> SubmissionKind? {
        SubmissionNaming.parseSubmission(courseName: a.courseName, title: a.title, type: a.type)
    }

    private func header(_ a: LocalAssignment, now: Date) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(a.title).font(.title3.weight(.semibold))
            Text(headline(a, now: now))
                .font(.title.weight(.bold))
                .monospacedDigit()
                .foregroundStyle(headlineColor(a, now: now))
            if let due = a.dueAt {
                Text("\(Self.dateText(due)) 締切").font(.body).monospacedDigit()
            }
            Text(a.courseName).font(.subheadline).foregroundStyle(Theme.muted)
            if a.type == "quiz" || a.quizKind != nil || a.status == .muted || a.mismatch {
                HStack(spacing: 4) {
                    if a.type == "quiz" || a.quizKind != nil { TagLabel("小テスト") }
                    if a.status == .muted { TagLabel("ミュート中") }
                    if a.mismatch { TagLabel("Canvasでは未提出", .red) }
                }
            }
            if a.mismatch {
                Text("提出済みにしていますが、Canvasでは未提出のままです。提出できているか確認してください。")
                    .font(.subheadline)
            }
            if let u = a.unlockAt, u > now {
                Text("\(Self.dateText(u)) に公開").font(.subheadline).monospacedDigit()
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func headline(_ a: LocalAssignment, now: Date) -> String {
        if a.status == .done { return a.doneSource == "canvas" ? "Canvasで提出済み" : "提出済み" }
        return a.dueAt == nil ? "締切なし" : JSTFormat.remainingText(a.dueAt, now: now)
    }

    private func headlineColor(_ a: LocalAssignment, now: Date) -> Color {
        if a.status == .done { return Theme.accent }
        switch Urgency.of(dueAt: a.dueAt, now: now) {
        case .overdue, .soon: return Theme.dangerRed
        case .near: return Theme.warningAmber
        case .normal, .none: return .primary
        }
    }

    private static func dateText(_ date: Date) -> String {
        let p = JSTFormat.dueParts(date)
        return "\(p.date)(\(p.weekday)) \(p.time)"
    }

    /// フォーム → Canvas → 「提出済みにする／ミュートする」。塗りのボタンは、その課題でいちばん使う 1 つだけ
    private func actions(_ a: LocalAssignment) -> some View {
        let isQuiz = a.type == "quiz" || a.quizKind != nil
        let isPending = a.status != .done
        let hasForm = !a.formUrls.isEmpty
        // 小テストの欄がある時は、アプリで受けられないと分かるまで Canvas を主にしない
        let hasQuizCard = a.quizKind == "new" || a.quizKind == "classic"
        let takesInApp = hasQuizCard && quizInApp == true
        let canvasIsMain = isQuiz && !hasForm && (!hasQuizCard || quizInApp == false)
        // 提出のカードや「アプリで受ける」に主ボタンがある時は、こちらは塗らない
        let submitsHere = (submissionKind(a) != nil && canSubmitDirectly) || acceptsFiles(a) || takesInApp
        return VStack(spacing: 8) {
            ForEach(Array(a.formUrls.enumerated()), id: \.offset) { i, s in
                if let url = URL(string: s) {
                    Link(destination: url) {
                        Label(a.formUrls.count > 1 ? "\(Self.formLabel(s))（\(i + 1)）" : Self.formLabel(s), systemImage: "square.and.pencil")
                            .frame(maxWidth: .infinity)
                    }
                    .prominent(isPending && !submitsHere && i == 0)
                }
            }

            Button {
                Task { await openInCanvas(a) }
            } label: {
                Label(opening ? "開いています…" : "Canvasで開く", systemImage: "safari").frame(maxWidth: .infinity)
            }
            .prominent(isPending && canvasIsMain)
            .disabled(opening || (a.htmlUrl == nil && !canSubmitDirectly))

            Button {
                Task { await model.perform(a.status == .done ? .undone : .done, assignmentId: a.id) }
            } label: {
                Text(a.status == .done ? "未提出に戻す" : "提出済みにする").frame(maxWidth: .infinity)
            }
            .prominent(isPending && !isQuiz && !hasForm && !submitsHere)

            if isPending {
                Text("「提出済みにする」は自分の印だけで、Canvasには送りません。")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .controlSize(.large)
    }

    /// この課題の授業の資料を、この画面の上に開く
    @ViewBuilder
    private func materialsButton(_ a: LocalAssignment) -> some View {
        if let course = model.courses.first(where: { $0.id == a.courseId }) {
            Button {
                materialsCourse = course
            } label: {
                Label("この授業の資料", systemImage: "folder").frame(maxWidth: .infinity)
            }
            .buttonStyle(.kadaiSecondary)
            .controlSize(.large)
        }
    }

    private var materialsPresented: Binding<Bool> {
        Binding(get: { materialsCourse != nil }, set: { if !$0 { materialsCourse = nil } })
    }

    private static func formLabel(_ s: String) -> String {
        if s.contains("forms.office.com") || s.contains("forms.microsoft.com") { return "Microsoft Forms を開く" }
        if s.contains("docs.google.com/forms") || s.contains("forms.gle") { return "Google フォームを開く" }
        return "フォームを開く"
    }

    private var submissionCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Canvasでの提出").font(.headline)
            if submission == nil, submissionState != .failed { ProgressView() }
            if submissionState == .failed {
                Text("取得できませんでした（オフラインかもしれません）").font(.subheadline).foregroundStyle(Theme.muted)
            }
            if let s = submission {
                if !s.available {
                    Text("まだ提出がないか、Canvasから見られません").font(.subheadline).foregroundStyle(Theme.muted)
                } else {
                    if let at = s.submittedAt {
                        Text("提出日時 \(Self.dateText(at))").font(.subheadline).monospacedDigit()
                    }
                    if let n = s.attempt { Text("\(n)回目の提出").font(.subheadline).foregroundStyle(Theme.muted) }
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

    private func description(_ a: LocalAssignment) -> some View {
        let blocks = descriptionCache.blocks(for: a.descriptionHtml ?? "")
        return VStack(alignment: .leading, spacing: 8) {
            Text("説明").font(.headline)
            if blocks.isEmpty {
                Text("説明はありません。").font(.subheadline).foregroundStyle(Theme.muted)
            }
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                blockView(block)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    @ViewBuilder
    private func blockView(_ rendered: DescriptionCache.Block) -> some View {
        switch rendered.block {
        case .heading(let level, _):
            Text(rendered.text).font(level <= 2 ? .title3.bold() : .headline)
        case .paragraph:
            Text(rendered.text).font(.body)
        case .listItem(let marker, _):
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(marker).font(.body)
                Text(rendered.text).font(.body)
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

    /// 一度分かった結果は覚えておき、次に開いた時はすぐ「提出する」を出す
    private func loadAcceptsUpload() async {
        guard canSubmitDirectly, let a = assignment, submissionKind(a) == nil, let api = model.services.api() else { return }
        if let accepts = try? await api.fetchAcceptsUpload(assignmentId: a.id) {
            model.uploadable[a.id] = accepts
        }
    }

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
        // 連携済みの人と運用者は 1 回限りのログイン済みリンクで開く。取れなければ通常の URL にする
        if canSubmitDirectly, let api = model.services.api(),
           let url = try? await api.canvasOpenURL(assignmentId: a.id) {
            web = WebTarget(url: url)
            return
        }
        if let s = a.htmlUrl, let url = URL(string: s) { web = WebTarget(url: url) }
    }
}

/// 説明の解析結果を、同じ HTML の間だけ覚える（表示の更新は起こさない）
private final class DescriptionCache {
    struct Block {
        var block: HTMLBlock
        var text: AttributedString
    }

    private var html: String?
    private var cached: [Block] = []

    @MainActor
    func blocks(for html: String) -> [Block] {
        if html != self.html {
            self.html = html
            cached = HTMLText.parse(html).map { Block(block: $0, text: AssignmentDetailView.attributed($0.spans)) }
        }
        return cached
    }
}

/// カウントダウンを出せなかった時に、理由を知らせる
private struct CountdownProblemAlert: ViewModifier {
    @Binding var problem: CountdownStart?
    @Environment(\.openURL) private var openURL

    private var isPresented: Binding<Bool> {
        Binding(get: { problem != nil }, set: { if !$0 { problem = nil } })
    }

    func body(content: Content) -> some View {
        content.alert("カウントダウンを出せません", isPresented: isPresented, presenting: problem) { shownProblem in
            if shownProblem == .disabled {
                Button("設定を開く") {
                    if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                }
            }
            Button("閉じる", role: .cancel) {}
        } message: { shownProblem in
            Text(shownProblem.message)
        }
    }
}
