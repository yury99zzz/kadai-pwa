import Foundation
import KadaiCore

/// 小テストを自分で解いて提出する画面の状態。
/// - 受験の開始も提出も取り消せない。画面が本人の確認を取ってから呼ぶ
/// - New Quizzes は、サーバーから受け取ったトークン（メモリだけ）で端末から直接やりとりする
@MainActor
final class QuizTakeModel: ObservableObject {
    enum Phase: Equatable {
        case loading
        case error(String)
        case ready
        case starting(String)
        case taking
        case submitting
        case result
    }

    struct Outcome {
        var score: Double?
        var pointsPossible: Double?
        var percentage: Double?
        var pending = false
        var restricted = false
        var questions: [QuizQuestion] = []
        var results: [QuizItemResult] = []
    }

    struct Conflict {
        var canvas: [Int: JSONValue]
        var draft: [Int: JSONValue]
    }

    @Published var phase: Phase = .loading
    @Published private(set) var info: QuizInfo?
    @Published private(set) var questions: [QuizQuestion] = []
    @Published private(set) var values: [Int: JSONValue] = [:]
    @Published var notice: String?
    @Published private(set) var conflict: Conflict?
    @Published private(set) var checking = false
    @Published private(set) var outcome: Outcome?
    @Published private(set) var canResume = false
    /// 読み込みに失敗していて、もう一度試せる
    @Published private(set) var canRetry = false
    /// 失敗したのが結果の読み込み（提出は済んでいる）
    private var resultFailed = false

    let assignmentId: String
    private let app: AppModel
    private let browserSessionId = UUID().uuidString.lowercased()
    private var nq: NqClient?
    private var participant: NqParticipant?
    private var psid = ""
    private var access: NqAccess?
    private var classic: ClassicQuizSession?
    private var attemptKey = ""
    private var busy = false
    private var loaded = false

    var isClassic: Bool { info?.kind == "classic" }

    init(assignmentId: String, app: AppModel) {
        self.assignmentId = assignmentId
        self.app = app
    }

    func close() { nq?.invalidate() }

    private func api() throws -> URLSessionKadaiAPI {
        guard let api = app.services.api() else { throw KadaiAPIError.unauthorized }
        return api
    }

    private func message(_ error: Error) -> String {
        if let e = error as? NqError { return e.message }
        return app.message(for: error)
    }

    // MARK: - 読み込み（受験は始めない）

    /// エラーの画面の「もう一度」。受験は始めない
    func retry() async {
        guard canRetry, !busy else { return }
        canRetry = false
        if resultFailed {
            resultFailed = false
            await showResult()
            return
        }
        loaded = false
        phase = .loading
        await load()
    }

    func load() async {
        if loaded { return }
        loaded = true
        canRetry = false
        do {
            let api = try api()
            let info = try await api.fetchQuizInfo(assignmentId: assignmentId)
            self.info = info
            // デモは両形式とも端末内の設問を使い、New Quizzes への接続を作らない。
            if info.kind == "classic" || app.services.isDemo {
                accept(try await api.classicSession(assignmentId: assignmentId))
            } else {
                guard info.inApp == true else {
                    phase = .error(info.inAppReason ?? "この小テストは、アプリではまだ受けられません。Canvasで受けてください。")
                    return
                }
                let launch = try await api.launchQuiz(assignmentId: assignmentId)
                let client = try NqClient(ltiOrigin: launch.ltiOrigin, accessToken: launch.accessToken, accountUuid: launch.accountUuid)
                nq?.invalidate()
                nq = client
                psid = launch.participantSessionId
                let p = try await client.participant(psid)
                participant = p
                canResume = p.status == "in_progress"
                if NqClient.submittedStatuses.contains(p.status) {
                    await showResult()
                } else {
                    phase = .ready
                }
            }
        } catch {
            loaded = false
            canRetry = true
            phase = .error(message(error))
        }
    }

    private func accept(_ session: ClassicQuizSession) {
        classic = session
        if session.submissionId == nil {
            phase = .ready
        } else if session.isCompleted {
            phase = .result
        } else if !session.questions.isEmpty {
            open(session.questions, resume: session.responses,
                 key: "classic-\(session.submissionId ?? 0)-\(session.attempt ?? 0)")
        } else {
            canRetry = true
            phase = .error("問題を読み込めませんでした。もう一度試すか、Canvasで続きを受けてください。")
        }
    }

    /// 回数は残っている時だけ、もう一度受けられるようにする
    var canRetake: Bool {
        guard info?.inApp == true, let a = info?.attempts else { return false }
        return a.unlimited == true || (a.remaining ?? 0) > 0
    }

    // MARK: - 開始（取り消せない）

    func start() async {
        guard !busy, phase == .ready || (phase == .result && isClassic) else { return }
        busy = true
        defer { busy = false }
        notice = nil
        let before = phase
        phase = .starting("受験を開始しています…")
        if isClassic || app.services.isDemo {
            do {
                outcome = nil
                accept(try await api().classicStart(assignmentId: assignmentId))
            } catch {
                phase = before
                notice = message(error)
            }
            return
        }
        guard let nq, let participant else { return }
        do {
            if participant.status != "in_progress" { try await nq.start(psid) }
            phase = .starting("問題を準備しています…")
            let access = try await nq.take(psid)
            try await nq.quizTake(access)
            let ready = try await nq.waitReady(access)
            if ready["status"]?.stringValue != "in_progress" {
                await showResult()
                return
            }
            let items = try await nq.items(access)
            let resume = try await nq.savedAnswers(access)
            self.access = access
            open(items, resume: resume, key: access.quizSessionId)
        } catch {
            // 開始してしまっていても、Canvas で再開できる
            loaded = false
            canRetry = true
            phase = .error("\(message(error))　受験を開始していた場合は、Canvasで続きを受けられます（回数は戻りません）。")
        }
    }

    private func open(_ items: [QuizQuestion], resume: [Int: JSONValue], key: String) {
        attemptKey = key
        questions = items
        let draft = (try? app.services.db.quizDraft(assignmentId: assignmentId, attemptKey: key, questions: items)) ?? [:]
        let resumed = QuizFlow.resume(canvas: resume, draft: draft)
        conflict = resumed.hasConflict ? Conflict(canvas: resume, draft: draft) : nil
        values = resumed.values
        phase = .taking
    }

    /// Canvas の回答と端末の下書きが違った時に、どちらを使うか
    func resolveConflict(useDraft: Bool) {
        guard let conflict else { return }
        values = useDraft ? QuizFlow.withDraft(canvas: conflict.canvas, draft: conflict.draft) : conflict.canvas
        self.conflict = nil
        saveDraft()
    }

    /// Canvas の回答を使うと消える、端末の下書きの数
    var discardedDraftCount: Int {
        conflict.map { QuizFlow.discardedDraftCount(canvas: $0.canvas, draft: $0.draft) } ?? 0
    }

    func set(_ position: Int, _ value: JSONValue) {
        guard !checking, phase == .taking else { return }
        values[position] = value
        saveDraft()
    }

    private func saveDraft() {
        try? app.services.db.saveQuizDraft(
            assignmentId: assignmentId, kind: isClassic ? "classic" : "new", attemptKey: attemptKey,
            questions: questions, values: values
        )
    }

    private func clearDraft() {
        try? app.services.db.clearQuizDraft(assignmentId: assignmentId, attemptKey: attemptKey)
    }

    // MARK: - 提出（取り消せない）

    var unanswered: [Int] { QuizAnswers.unansweredNumbers(questions, values) }
    var unsupported: [QuizQuestion] { QuizAnswers.unsupported(questions) }
    var canSubmit: Bool { !checking && conflict == nil && unsupported.isEmpty && !values.isEmpty }

    func submit() async {
        guard !busy, phase == .taking, canSubmit else { return }
        busy = true
        checking = true
        notice = nil
        defer {
            busy = false
            checking = false
        }
        if isClassic || app.services.isDemo { await submitClassic() } else { await submitNew() }
    }

    private func submitClassic() async {
        guard let classic else { return }
        phase = .submitting
        do {
            let result = try await api().classicSubmit(assignmentId: assignmentId, session: classic, values: values)
            clearDraft()
            self.classic = result
            if app.services.isDemo && !isClassic { outcome = Outcome(score: 8, pointsPossible: 10, percentage: 0.8) }
            phase = .result
            // 残り回数が変わるので、取り直すまでは「もう一度受験する」を出さない
            info?.attempts = nil
            await afterSubmit()
            if let next = try? await api().fetchQuizInfo(assignmentId: assignmentId) { info = next }
        } catch {
            phase = .taking
            notice = "\(message(error))　入力はこの画面に保持しています。"
        }
    }

    private func submitNew() async {
        guard let nq, let access else { return }
        // ここまでの失敗は、必ず提出の前
        do {
            let session = try await nq.quizSession(access)
            guard session["status"]?.stringValue == "in_progress" else {
                notice = "受験中の状態ではありません。提出状態をCanvasで確認してください。"
                return
            }
            let current = try await nq.items(access)
            guard QuizFlow.matchesForSubmit(
                screen: questions, current: current,
                expected: session["quiz"]?["quiz_entries_count"]?.intValue, values: values
            ) else {
                notice = "問題の取得漏れ、重複、または変更を検出しました。提出していません。画面を開き直して確認してください。"
                return
            }
        } catch {
            notice = "\(message(error))　まだ提出していません。答えはこの画面に残っています。"
            return
        }
        phase = .submitting
        let body = QuizAnswers.submitBody(
            questions, values, quizSessionId: access.quizSessionId, browserSessionId: browserSessionId,
            nowMilliseconds: Int(Date().timeIntervalSince1970 * 1000)
        )
        do {
            try await nq.submit(access, body: body)
        } catch {
            // エラー応答・通信切断は成功とみなさず、サーバーの状態を確かめる
            let state = try? await nq.quizSession(access)
            if !NqClient.submittedStatuses.contains(state?["status"]?.stringValue ?? "") {
                phase = .taking
                notice = "\(message(error))　提出済みを確認できません。答えはこの画面に残っています。Canvasで状態を確認してから、もう一度試してください。"
                return
            }
        }
        clearDraft()
        try? await nq.finish(psid) // 確定に失敗しても答えは提出済み
        Task { await afterSubmit() }
        await showResult()
    }

    private func afterSubmit() async {
        try? await api().refreshCanvasNow()
        await app.sync()
    }

    private func showResult() async {
        guard let nq else { return }
        outcome = Outcome(pending: true, questions: questions)
        phase = .result
        do {
            let r = try await nq.resultsAccess(psid)
            guard !r.restricted, let access = r.access else {
                outcome = Outcome(restricted: true)
                return
            }
            let session = try await nq.waitGraded(access)
            let status = session["status"]?.stringValue ?? ""
            let result = session["authoritative_result"]
            var out = Outcome(
                score: result?["score"]?.doubleValue,
                pointsPossible: result?["points_possible"]?.doubleValue,
                percentage: result?["percentage"]?.doubleValue,
                pending: status != "graded",
                questions: questions
            )
            if status == "graded" || status == "needs_grading" {
                // 点数だけでも出せるように、問題ごとの結果の失敗は無視する
                if out.questions.isEmpty { out.questions = (try? await nq.items(access)) ?? [] }
                if let id = result?["id"]?.idString {
                    out.results = (try? await nq.itemResults(access, resultId: id)) ?? []
                }
            }
            outcome = out
        } catch {
            resultFailed = true
            canRetry = true
            phase = .error("結果を読めませんでした（提出は済んでいます）。\(message(error))")
        }
    }
}
