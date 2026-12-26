import Foundation

/// New Quizzes の受験の通信（LTI とクイズ API を端末から直接呼ぶ）。Web 版の quiz/nqClient.ts と同じ。
/// - Canvas に触る部分はサーバー（quiz-launch）が行い、ここへは LTI のトークンと受験セッションの ID だけが渡る
/// - トークンはメモリにだけ置く。保存しない・ログに出さない
/// - 呼び先は https の *.instructure.com だけ（サーバーが返した host でも検査する）
/// - 受験の開始（PATCH）は取り消せない。呼ぶのは画面が本人の確認を取ってから
public struct NqError: Error, Equatable, Sendable {
    public enum Kind: Sendable, Equatable { case conflict, forbidden, unauthorized, network, timeout, failed, other }
    public var message: String
    public var kind: Kind
    public init(_ message: String, _ kind: Kind = .other) {
        self.message = message
        self.kind = kind
    }
}

public struct NqParticipant: Sendable, Equatable {
    public var status: String
    public var maxAttempts: Int?
    public var completedAttempts: Int?
}

public struct NqAccess: Sendable, Equatable {
    public var host: String
    public var token: String
    public var quizSessionId: String
}

public struct NqResultsAccess: Sendable, Equatable {
    /// 先生が結果の表示を制限している
    public var restricted: Bool
    public var access: NqAccess?
}

public final class NqClient: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    public static let submittedStatuses: Set<String> = ["creating_responses", "autograding", "needs_grading", "graded"]

    private let ltiOrigin: String
    private let accessToken: String
    private let accountUuid: String
    private var session: URLSession!

    public init(ltiOrigin: String, accessToken: String, accountUuid: String, configuration: URLSessionConfiguration = .ephemeral) throws {
        self.ltiOrigin = try Self.allowedOrigin(ltiOrigin)
        self.accessToken = accessToken
        self.accountUuid = accountUuid
        super.init()
        configuration.httpCookieStorage = nil
        configuration.httpShouldSetCookies = false
        configuration.urlCache = nil
        configuration.timeoutIntervalForRequest = 30
        session = URLSession(configuration: configuration, delegate: self, delegateQueue: nil)
    }

    /// 通信を終えて、トークンを持つセッションを捨てる
    public func invalidate() { session.invalidateAndCancel() }

    /// 呼び先は https の *.instructure.com だけ。違えば例外
    public static func allowedOrigin(_ text: String) throws -> String {
        guard let comps = URLComponents(string: text), comps.scheme?.lowercased() == "https",
              let host = comps.host?.lowercased(), host.hasSuffix(".instructure.com"), comps.user == nil else {
            throw NqError("呼び先が許可されていないホストです")
        }
        return "https://\(host)" + (comps.port.map { ":\($0)" } ?? "")
    }

    /// 別のホストへの転送は追わない（Authorization を渡さないため）
    public func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest
    ) async -> URLRequest? {
        let same = request.url?.scheme == "https" && request.url?.host == task.originalRequest?.url?.host
        return same ? request : nil
    }

    // MARK: - 低レベル

    private func send(_ url: String, method: String, headers: [String: String], body: Data? = nil) async throws -> (Data, HTTPURLResponse) {
        guard let target = URL(string: url) else { throw NqError("呼び先のURLが不正です") }
        _ = try Self.allowedOrigin(url)
        var req = URLRequest(url: target)
        req.httpMethod = method
        for (k, v) in headers { req.setValue(v, forHTTPHeaderField: k) }
        req.httpBody = body
        do {
            let (data, response) = try await session.data(for: req)
            guard let http = response as? HTTPURLResponse else { throw NqError("通信に失敗しました", .network) }
            return (data, http)
        } catch let e as NqError {
            throw e
        } catch {
            throw NqError("通信に失敗しました。接続を確認してください", .network)
        }
    }

    private var ltiHeaders: [String: String] {
        ["Authorization": "Bearer \(accessToken)", "X-Domain": accountUuid, "Accept": "application/json", "Content-Type": "application/json"]
    }

    private func quizHeaders(_ token: String) -> [String: String] {
        ["Authorization": token, "AuthType": "Signature", "Accept": "application/json", "Content-Type": "application/json"]
    }

    private static func failure(_ status: Int, _ what: String) -> NqError {
        switch status {
        case 401: return NqError("\(what)：認証が切れました。もう一度開き直してください", .unauthorized)
        case 403: return NqError("\(what)：権限がありません", .forbidden)
        case 409: return NqError("\(what)：いまは受けられません（別の受験が進行中の可能性があります）", .conflict)
        case 422: return NqError("\(what)：要求が受け付けられませんでした。提出状態を確認してください")
        default: return NqError("\(what)に失敗しました（\(status)）")
        }
    }

    private func checked(_ result: (Data, HTTPURLResponse), _ what: String) throws -> (Data, HTTPURLResponse) {
        guard (200..<300).contains(result.1.statusCode) else { throw Self.failure(result.1.statusCode, what) }
        return result
    }

    private func json(_ data: Data, _ what: String) throws -> JSONValue {
        do { return try JSONDecoder().decode(JSONValue.self, from: data) } catch { throw NqError("\(what)：応答を読めませんでした") }
    }

    private func getJSON(_ url: String, method: String = "GET", headers: [String: String], _ what: String) async throws -> JSONValue {
        let (data, _) = try checked(try await send(url, method: method, headers: headers), what)
        return try json(data, what)
    }

    private static func escaped(_ id: String) -> String {
        id.addingPercentEncoding(withAllowedCharacters: CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-_"))) ?? ""
    }

    // MARK: - 受験セッション（LTI）

    private func participantURL(_ psid: String, _ suffix: String = "") -> String {
        "\(ltiOrigin)/api/participant_sessions/\(Self.escaped(psid))\(suffix)"
    }

    /// 受験の状態。受験は始めない
    public func participant(_ psid: String) async throws -> NqParticipant {
        let j = try await getJSON(participantURL(psid), headers: ltiHeaders, "受験の状態の取得")
        return NqParticipant(
            status: j["participant_session"]?["status"]?.stringValue ?? "",
            maxAttempts: j["max_attempts"]?.intValue,
            completedAttempts: j["completed_attempt_count"]?.intValue
        )
    }

    /// 受験を始める（PATCH）。**始めた時点で1回分が使われる。取り消せない**
    public func start(_ psid: String) async throws {
        _ = try checked(try await send(participantURL(psid), method: "PATCH", headers: ltiHeaders), "受験の開始")
    }

    private func access(_ j: JSONValue) throws -> NqAccess {
        NqAccess(
            host: try Self.allowedOrigin(j["host"]?.stringValue ?? ""),
            token: j["token"]?.stringValue ?? "",
            quizSessionId: j["quiz_api_quiz_session_id"]?.idString ?? ""
        )
    }

    /// 受験用のトークンを得る
    public func take(_ psid: String) async throws -> NqAccess {
        try access(try await getJSON(participantURL(psid, "/take"), method: "POST", headers: ltiHeaders, "受験の準備"))
    }

    /// 受験の確定（提出の後）。失敗しても答えは提出済み
    public func finish(_ psid: String) async throws {
        _ = try checked(try await send(participantURL(psid), method: "PATCH", headers: ltiHeaders), "受験の確定")
    }

    public func resultsAccess(_ psid: String) async throws -> NqResultsAccess {
        let j = try await getJSON(participantURL(psid, "/results"), headers: ltiHeaders, "結果の取得")
        let permissions = j["participant_session"]?["view_permissions"]
        let hidden = (j["host"]?.stringValue ?? "").isEmpty || (j["token"]?.stringValue ?? "").isEmpty
            || permissions?["result_view_restricted"]?.boolValue == true
            || permissions?["can_see_results_items"]?.boolValue == false
            || permissions?["can_see_results_page"]?.boolValue == false
        if hidden { return NqResultsAccess(restricted: true, access: nil) }
        return NqResultsAccess(restricted: false, access: try access(j))
    }

    // MARK: - クイズ API

    private func sessionURL(_ a: NqAccess, _ suffix: String = "") -> String {
        "\(a.host)/api/quiz_sessions/\(Self.escaped(a.quizSessionId))\(suffix)"
    }

    public func quizTake(_ a: NqAccess) async throws {
        _ = try checked(try await send(sessionURL(a, "/take"), method: "POST", headers: quizHeaders(a.token)), "問題の準備")
    }

    public func quizSession(_ a: NqAccess) async throws -> JSONValue {
        try await getJSON(sessionURL(a), headers: quizHeaders(a.token), "受験の状態の取得")
    }

    /// 問題の準備ができる（in_progress）まで待つ。1秒から2倍ずつ最大15秒間隔、90秒まで
    public func waitReady(_ a: NqAccess) async throws -> JSONValue {
        var waited = 0.0
        var delay = 1.0
        while true {
            let s = try await quizSession(a)
            let status = s["status"]?.stringValue ?? ""
            if status == "in_progress" || Self.submittedStatuses.contains(status) { return s }
            if status == "failed_to_start" || status == "failure" {
                throw NqError("受験を開始できませんでした。Canvasで受けてください", .failed)
            }
            if waited >= 90 { throw NqError("問題の準備に時間がかかっています。もう一度開いてください", .timeout) }
            try await Task.sleep(for: .seconds(delay))
            waited += delay
            delay = min(delay * 2, 15)
        }
    }

    /// Link ヘッダのページ分割をたどって、一覧を全部取る
    private func pages(_ first: String, _ a: NqAccess, _ what: String) async throws -> [JSONValue] {
        var out: [JSONValue] = []
        var url: String? = first
        var seen: Set<String> = []
        var page = 0
        while let current = url, page < 50 {
            guard try Self.allowedOrigin(current) == a.host, !seen.contains(current) else { throw NqError("\(what)のページ送りが不正です") }
            seen.insert(current)
            let (data, http) = try checked(try await send(current, method: "GET", headers: quizHeaders(a.token)), what)
            guard let rows = try json(data, what).arrayValue else { throw NqError("\(what)：応答の形が想定と違います") }
            out.append(contentsOf: rows)
            url = Self.nextLink(http.value(forHTTPHeaderField: "Link"))
            page += 1
        }
        if url != nil { throw NqError("\(what)をすべてできませんでした。提出せず、Canvasで確認してください") }
        return out
    }

    static func nextLink(_ header: String?) -> String? {
        guard let header, let regex = try? NSRegularExpression(pattern: #"<([^>]+)>;\s*rel="?next"?"#),
              let m = regex.firstMatch(in: header, range: NSRange(header.startIndex..., in: header)),
              let r = Range(m.range(at: 1), in: header) else { return nil }
        return String(header[r])
    }

    /// 問題の一覧。順番は返されたまま
    public func items(_ a: NqAccess) async throws -> [QuizQuestion] {
        let rows = try await pages(sessionURL(a, "/session_items"), a, "問題の取得")
        let questions = rows.compactMap(QuizQuestion.init)
        if questions.count != rows.count { throw NqError("問題の取得：読めない問題があります。提出せず、Canvasで確認してください") }
        return questions
    }

    private func resumeData(_ a: NqAccess) async throws -> [Int: JSONValue] {
        let j = try await getJSON(sessionURL(a, "/session_item_responses/resume_data"), headers: quizHeaders(a.token), "保存済みの答えの取得")
        var out: [Int: JSONValue] = [:]
        for r in j.arrayValue ?? [] {
            if let position = r["position"]?.intValue, let value = r["user_response"]?["value"] { out[position] = value }
        }
        return out
    }

    /// 保存済みの答え。1回だけ取り直し、それでも読めなければ止める（空のまま始めて上書きしないため）
    public func savedAnswers(_ a: NqAccess) async throws -> [Int: JSONValue] {
        if let first = try? await resumeData(a) { return first }
        try await Task.sleep(for: .seconds(1))
        do { return try await resumeData(a) } catch {
            throw NqError("Canvasに保存済みの答えがあるか確認できないため、問題を開いていません。少し待ってから、もう一度開いてください。")
        }
    }

    /// 提出（取り消せない）
    public func submit(_ a: NqAccess, body: [String: Any]) async throws {
        let data = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        _ = try checked(try await send(sessionURL(a, "/submit"), method: "POST", headers: quizHeaders(a.token), body: data), "提出")
    }

    /// 採点が終わるまで待つ（2秒ごと、最大60秒）
    public func waitGraded(_ a: NqAccess) async throws -> JSONValue {
        var waited = 0
        while true {
            let s = try await quizSession(a)
            let status = s["status"]?.stringValue ?? ""
            if status == "graded" || status == "needs_grading" || status == "failure" || waited >= 60 { return s }
            try await Task.sleep(for: .seconds(2))
            waited += 2
        }
    }

    public func itemResults(_ a: NqAccess, resultId: String) async throws -> [QuizItemResult] {
        let url = sessionURL(a, "/results/\(Self.escaped(resultId))/session_item_results")
        return try await pages(url, a, "問題ごとの結果の取得").compactMap(QuizItemResult.init)
    }
}
