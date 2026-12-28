import KadaiCore
import SwiftUI

/// 小テストをアプリで受ける画面。自分で解いて提出する（他の人の回答や、共有された正答は出さない）。
struct QuizTakeView: View {
    let title: String
    let htmlUrl: String?
    @StateObject private var quiz: QuizTakeModel
    @EnvironmentObject private var app: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var understood = false
    @State private var asksSubmit = false
    @State private var asksClose = false
    @State private var asksUseCanvas = false
    @State private var web: WebTarget?

    init(assignment: LocalAssignment, app: AppModel) {
        self.title = assignment.title
        self.htmlUrl = assignment.htmlUrl
        _quiz = StateObject(wrappedValue: QuizTakeModel(assignmentId: assignment.id, app: app))
    }

    private var canvasBase: URL {
        htmlUrl.flatMap { URL(string: $0) }
            .flatMap { URL(string: "https://\($0.host ?? "nu.instructure.com")") }
            ?? URL(string: "https://nu.instructure.com")!
    }

    // 型の判定が終わらなくなるので、式は小さく分ける
    var body: some View {
        withConflictAlert
            .holdsNavigation()
    }

    private var withConflictAlert: some View {
        withAlerts
            .alert("端末の下書きを捨てますか？", isPresented: $asksUseCanvas) {
                Button("下書き\(quiz.discardedDraftCount)件を捨てる", role: .destructive) {
                    quiz.resolveConflict(useDraft: false)
                }
                Button("戻る", role: .cancel) {}
            } message: {
                Text("Canvasの保存済み回答を使います。この端末の下書き\(quiz.discardedDraftCount)件は消えて、元に戻せません。")
            }
    }

    private var scroller: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    Color.clear.frame(height: 0).id("top")
                    if app.deepLink != nil {
                        Text("通知の行き先は、この画面を閉じると開きます。")
                            .font(.footnote)
                            .foregroundStyle(Theme.muted)
                    }
                    content
                }
                .padding(16)
            }
            .scrollDismissesKeyboard(.interactively)
            .onChange(of: quiz.phase) { old, new in
                proxy.scrollTo("top", anchor: .top)
                announce(from: old, to: new)
            }
        }
    }

    private var navigation: some View {
        NavigationStack {
            scroller
                .background(Theme.bg)
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { closeButton }
                }
        }
    }

    private var closeButton: some View {
        Button("閉じる") {
            if quiz.phase == .taking { asksClose = true } else { dismiss() }
        }
        .disabled(busy)
    }

    private var withFeedback: some View {
        navigation
            .interactiveDismissDisabled()
            .sensoryFeedback(trigger: quiz.phase) { (old: QuizTakeModel.Phase, new: QuizTakeModel.Phase) -> SensoryFeedback? in
                old == .submitting && new == .result ? .success : nil
            }
            .sensoryFeedback(trigger: quiz.notice) { (_: String?, new: String?) -> SensoryFeedback? in
                new == nil ? nil : .error
            }
    }

    private var withLifecycle: some View {
        withFeedback
            .task { await start() }
            .onDisappear { quiz.close() }
            .sheet(item: $web, onDismiss: { Task { await app.refreshAfterAction() } }) { target in
                if app.services.isDemo {
                    ContentUnavailableView("デモでは Canvas を開きません", systemImage: "network.slash")
                } else {
                    SafariView(url: target.url).ignoresSafeArea()
                }
            }
    }

    private var withAlerts: some View {
        withLifecycle
            .alert("画面を閉じますか？", isPresented: $asksClose) {
                Button("閉じる") { dismiss() }
                Button("続ける", role: .cancel) {}
            } message: {
                Text("受験は終わりません。答えはこの端末に下書き保存されていて、もう一度開くと続けられます。提出はしていません。")
            }
            .alert("提出しますか？", isPresented: $asksSubmit) {
                Button("提出する（取り消せません）", role: .destructive) { Task { await quiz.submit() } }
                Button("戻る", role: .cancel) {}
            } message: {
                Text(submitMessage)
            }
    }

    private var submitMessage: String {
        if quiz.unanswered.isEmpty { return "提出すると、答えは変えられません。" }
        return "未回答の問題があります：問\(numbers(quiz.unanswered))\n提出すると、答えは変えられません。"
    }

    private func announce(from old: QuizTakeModel.Phase, to new: QuizTakeModel.Phase) {
        if old == .submitting && new == .result {
            AccessibilityNotification.Announcement("小テストを提出しました").post()
        }
    }

    private func start() async {
        await quiz.load()
        #if DEBUG
        if DemoMode.isOn, UserDefaults.standard.string(forKey: "kadai-quiz") == "start", quiz.phase == .ready {
            await quiz.start()
        }
        #endif
    }

    private var busy: Bool {
        if case .starting = quiz.phase { return true }
        return quiz.phase == .submitting
    }

    private func numbers(_ list: [Int]) -> String { list.map(String.init).joined(separator: "、") }

    @ViewBuilder
    private var content: some View {
        switch quiz.phase {
        case .loading:
            ProgressView("条件を確認しています…").frame(maxWidth: .infinity).padding(.vertical, 24)
        case .error(let message):
            VStack(alignment: .leading, spacing: 12) {
                Text(message).font(.subheadline).foregroundStyle(Theme.dangerRed)
                if quiz.canRetry { retryButton }
                canvasButton("Canvasで開く（ログイン不要）")
                    .prominent(!quiz.canRetry)
            }
            .fullCard()
        case .ready:
            ready
        case .starting(let step):
            ProgressView(step).frame(maxWidth: .infinity).padding(.vertical, 24)
        case .submitting:
            ProgressView("提出しています…画面を閉じないでください。").frame(maxWidth: .infinity).padding(.vertical, 24)
        case .taking:
            if let conflict = quiz.conflict { conflictView(conflict) } else { taking }
        case .result:
            result
        }
    }

    private var retryButton: some View {
        Button {
            Task { await quiz.retry() }
        } label: {
            Label("もう一度", systemImage: "arrow.clockwise").frame(maxWidth: .infinity)
        }
        .buttonStyle(.kadaiPrimary)
    }

    private func canvasButton(_ label: String) -> some View {
        Button {
            Task { await openInCanvas() }
        } label: {
            Label(label, systemImage: "safari").frame(maxWidth: .infinity)
        }
    }

    private func openInCanvas() async {
        if app.canvasLinked || app.me?.isAdmin == true, let api = app.services.api(),
           let url = try? await api.canvasOpenURL(assignmentId: quiz.assignmentId) {
            web = WebTarget(url: url)
            return
        }
        if let s = htmlUrl, let url = URL(string: s) { web = WebTarget(url: url) }
    }

    @ViewBuilder
    private var noticeText: some View {
        if let notice = quiz.notice {
            Text(notice).font(.footnote).foregroundStyle(Theme.dangerRed).fullCard()
        }
    }

    // MARK: - 始める前

    @ViewBuilder
    private var ready: some View {
        noticeText
        if let info = quiz.info {
            VStack(alignment: .leading, spacing: 12) {
                Text("小テスト（\(quiz.isClassic ? "クラシッククイズ" : "New Quizzes")）をこのアプリで受けます")
                    .font(.subheadline)
                    .foregroundStyle(Theme.muted)
                QuizBetaNotice()
                QuizConditions(info: info)
                if info.inApp != true {
                    Text(info.inAppReason ?? "この設定はCanvasで受けてください。").font(.subheadline)
                    canvasButton("Canvasで受ける").buttonStyle(.kadaiPrimary)
                } else if let a = info.attempts, a.unlimited != true, a.remaining == 0 {
                    Text("受験できる回数を使い切っています。").font(.subheadline)
                } else {
                    startBox(info)
                }
            }
            .fullCard()
        }
    }

    @ViewBuilder
    private func startBox(_ info: QuizInfo) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(quiz.canResume
                ? "受験は進行中です。再開できます。"
                : "開始すると、受験回数のうち1回分が使われます。取り消せません。")
            Text("提出も取り消せません。アプリで答えられない形式の問題があった場合は、Canvasで続きを受けてください（使った回数は戻りません）。")
            Text("Canvasの画面で受ける時と違い、操作の記録（画面の切り替えなど）はCanvasに送られません。授業の決まりでCanvasの画面で受ける必要がある時は「Canvasで受ける」を使ってください。")
        }
        .font(.footnote)
        .foregroundStyle(Theme.dangerRed)
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.dangerSoft)
        .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))

        Toggle("上の内容を理解して、\(quiz.canResume ? "再開" : "開始")します", isOn: $understood)
            .font(.subheadline)
        Button {
            understood = false
            Task { await quiz.start() }
        } label: {
            Text(quiz.canResume ? "再開する" : "受験を開始する").frame(maxWidth: .infinity)
        }
        .buttonStyle(.kadaiPrimary)
        .disabled(!understood)
        canvasButton("Canvasで受ける").buttonStyle(.kadaiSecondary)
    }

    // MARK: - 回答中

    @ViewBuilder
    private var taking: some View {
        let unsupported = quiz.unsupported
        if !unsupported.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text("問\(numbers(unsupported.map(\.number)))は、アプリではまだ答えられない形式です。このアプリでは提出できません。Canvasで続きを受けてください（使った回数は戻りません）。")
                    .font(.footnote)
                    .foregroundStyle(Theme.dangerRed)
                canvasButton("Canvasで開く（ログイン不要）").buttonStyle(.kadaiSecondary)
            }
            .fullCard()
        }
        ForEach(quiz.questions) { q in
            QuizQuestionView(
                question: q, value: quiz.values[q.position], canvasBase: canvasBase, readOnly: quiz.checking,
                update: { quiz.set(q.position, $0) }, openInCanvas: { Task { await openInCanvas() } }
            )
        }
        let total = quiz.questions.filter(\.isQuestion).count
        let missing = quiz.unanswered
        VStack(alignment: .leading, spacing: 8) {
            Text("回答済み：\(total - missing.count) / \(total)").font(.subheadline.weight(.semibold))
            if !missing.isEmpty {
                Text("未回答：問\(numbers(missing))").font(.footnote).foregroundStyle(Theme.muted)
            }
            Text(quiz.isClassic
                ? "答えはこの端末に下書き保存されます。提出する時に、Canvasへ回答の保存と提出をします。"
                : "答えはこの端末に自動で保存されます（閉じても、同じ端末で再開すれば戻ります）。提出するまでサーバーには送られません。")
                .font(.footnote)
                .foregroundStyle(Theme.muted)
            if let notice = quiz.notice {
                Text(notice).font(.footnote).foregroundStyle(Theme.dangerRed)
            }
            Button {
                asksSubmit = true
            } label: {
                Text(quiz.checking ? "確認しています…" : "提出する…").frame(maxWidth: .infinity)
            }
            .buttonStyle(.kadaiPrimary)
            .disabled(!quiz.canSubmit)
        }
        .fullCard()
    }

    @ViewBuilder
    private func conflictView(_ conflict: QuizTakeModel.Conflict) -> some View {
        Text("Canvasの保存済み回答と、この端末の下書きが異なります。どちらが新しいか確認できません。使う回答を選んでください。")
            .font(.subheadline)
            .fullCard()
        ForEach(quiz.questions.filter { conflict.draft[$0.position] != nil }) { q in
            Text("Canvasの保存済み回答").font(.footnote.weight(.bold)).foregroundStyle(Theme.muted)
            QuizQuestionView(question: q, value: conflict.canvas[q.position], canvasBase: canvasBase, readOnly: true,
                             update: { _ in }, openInCanvas: {})
            Text("端末の下書き").font(.footnote.weight(.bold)).foregroundStyle(Theme.muted)
            QuizQuestionView(question: q, value: conflict.draft[q.position], canvasBase: canvasBase, readOnly: true,
                             update: { _ in }, openInCanvas: {})
        }
        Button {
            // 下書きが消える方だけ、件数を見せて確かめる
            if quiz.discardedDraftCount > 0 { asksUseCanvas = true } else { quiz.resolveConflict(useDraft: false) }
        } label: { Text("Canvasの回答を使う").frame(maxWidth: .infinity) }
            .buttonStyle(.kadaiSecondary)
        Button { quiz.resolveConflict(useDraft: true) } label: { Text("端末の下書きを使う").frame(maxWidth: .infinity) }
            .buttonStyle(.kadaiSecondary)
    }

    // MARK: - 結果

    @ViewBuilder
    private var result: some View {
        noticeText
        VStack(alignment: .leading, spacing: 10) {
            Text("提出しました").font(.footnote).foregroundStyle(Theme.muted)
            if quiz.isClassic {
                Text("提出済みです。採点結果の詳細はCanvasで確認してください。").font(.subheadline)
                if quiz.canRetake, let attempts = quiz.info?.attempts {
                    Text("受験回数：\(attempts.text)").font(.footnote).foregroundStyle(Theme.muted)
                    Button {
                        quiz.phase = .ready
                        understood = false
                    } label: {
                        Text("もう一度受験する").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.kadaiSecondary)
                }
            } else if let outcome = quiz.outcome {
                outcomeView(outcome)
            }
            canvasButton("Canvasで結果を見る").buttonStyle(.kadaiSecondary)
        }
        .fullCard()
    }

    @ViewBuilder
    private func outcomeView(_ o: QuizTakeModel.Outcome) -> some View {
        if o.restricted {
            Text("この小テストは、先生の設定で結果（点数や正誤）が表示されません。提出は済んでいます。").font(.subheadline)
        } else {
            if o.pending && o.score == nil {
                HStack(spacing: 8) {
                    ProgressView()
                    Text("採点しています…").font(.subheadline)
                }
            }
            if let score = o.score, let points = o.pointsPossible {
                Text("\(QuizScore.text(score)) / \(QuizScore.text(points)) 点\(o.percentage.map { "（\(Int(($0 * 100).rounded()))%）" } ?? "")")
                    .font(.title2.weight(.bold))
                    .monospacedDigit()
            }
            let questions = o.questions.filter(\.isQuestion)
            let correct = questions.filter { q in o.results.first { $0.position == q.position }?.isCorrect == true }.count
            let full = !o.pending && (o.pointsPossible ?? 0) > 0 && o.score == o.pointsPossible
            if correct > 0 || full {
                Text(!o.pending && correct == questions.count && correct > 0 ? "全問正解です。" : full ? "満点です。" : "正解と判定された設問は \(correct) 問です。")
                    .font(.subheadline)
            }
            ForEach(o.results.sorted { $0.position < $1.position }, id: \.position) { r in
                resultRow(r, o.questions.first { $0.position == r.position })
            }
        }
    }

    private func resultRow(_ r: QuizItemResult, _ q: QuizQuestion?) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                Image(systemName: r.isCorrect == true ? "checkmark.circle.fill" : r.isCorrect == false ? "xmark.circle.fill" : "circle")
                    .foregroundStyle(r.isCorrect == true ? Theme.accent : r.isCorrect == false ? Theme.dangerRed : Theme.muted)
                    .accessibilityLabel(r.isCorrect == true ? "正解" : r.isCorrect == false ? "不正解" : "判定なし")
                Text("問\(q?.number ?? r.position + 1)：\(r.score.map(QuizScore.text) ?? "—") / \(r.pointsPossible.map(QuizScore.text) ?? "—") 点")
                    .font(.subheadline)
            }
            if let q {
                ForEach(Array(r.detail(q).enumerated()), id: \.offset) { _, line in
                    VStack(alignment: .leading, spacing: 0) {
                        if let mine = line.mine { Text("\(line.label.isEmpty ? "" : "\(line.label)：")あなたの答え「\(mine)」") }
                        if line.ok == false, let correct = line.correct { Text("正解「\(correct)」").bold() }
                    }
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
                    .padding(.leading, 24)
                }
            }
        }
    }
}
