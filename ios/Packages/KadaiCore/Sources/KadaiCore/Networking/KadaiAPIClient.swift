import Foundation

public enum KadaiAPIError: Error, Equatable {
    /// 通信できなかった（圏外・タイムアウトなど）。操作は捨てずに後で再送する。
    case network
    /// 認証切れ（401）。端末の登録を消さず、再ログインを促す。
    case unauthorized
    /// サーバーが断った（4xx / 5xx）。
    case http(Int)
    case decoding
}

extension KadaiAPIError {
    /// 読み込みに失敗した時の詳しい理由（診断用。画面の案内に添える）。
    public nonisolated(unsafe) static var lastDecodingDetail = ""

    /// サーバー側の失敗（5xx）。通信はできているので、ほかの課題の操作や取り込みは続けてよい。
    public var isServerFailure: Bool {
        if case .http(let code) = self { return (500..<600).contains(code) }
        return false
    }

    /// 溜めた操作を再送してもずっと失敗する種類か（課題が消えた等）。捨てて先へ進んでよい。
    public var isPermanentRejection: Bool {
        if case .http(let code) = self {
            return (400..<500).contains(code) && code != 401 && code != 408 && code != 429
        }
        return false
    }
}

/// サーバーとの通信。SyncEngine はこのプロトコルだけを見るので、テストでは偽物に差し替える。
public protocol KadaiAPI: Sendable {
    func fetchSync(calendarStart: String?, calendarEnd: String?) async throws -> SyncResponse
    func send(_ mutation: PendingMutation) async throws
    func fetchWidgetSummary() async throws -> WidgetSummary
    /// ETag が同じなら nil（304）。
    func fetchSyllabusBundle(ifNoneMatch etag: String?) async throws -> SyllabusBundle?
}

public struct URLSessionKadaiAPI: KadaiAPI {
    public let baseURL: URL
    public let tokenProvider: @Sendable () -> String?
    private let session: URLSession

    public init(baseURL: URL, session: URLSession = .shared, tokenProvider: @escaping @Sendable () -> String?) {
        self.baseURL = baseURL
        self.session = session
        self.tokenProvider = tokenProvider
    }

    func makeRequest(path: String, query: [URLQueryItem] = [], method: String = "GET") -> URLRequest {
        var comps = URLComponents(url: baseURL.appendingPathComponent(path), resolvingAgainstBaseURL: false)!
        let items = query.filter { $0.value != nil }
        if !items.isEmpty { comps.queryItems = items }
        var req = URLRequest(url: comps.url!)
        req.httpMethod = method
        req.timeoutInterval = 20
        if let token = tokenProvider() {
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        return req
    }

    func perform(_ req: URLRequest) async throws -> (Data, HTTPURLResponse) {
        do {
            let (data, resp) = try await session.data(for: req)
            guard let http = resp as? HTTPURLResponse else { throw KadaiAPIError.network }
            return (data, http)
        } catch is URLError {
            throw KadaiAPIError.network
        }
    }

    func check(_ http: HTTPURLResponse) throws {
        if http.statusCode == 401 { throw KadaiAPIError.unauthorized }
        if !(200..<300).contains(http.statusCode) { throw KadaiAPIError.http(http.statusCode) }
    }

    func decode<T: Decodable>(_ type: T.Type, from data: Data) throws -> T {
        do { return try KadaiJSON.decoder.decode(type, from: data) } catch {
            KadaiAPIError.lastDecodingDetail = "\(type): \(error)"
            throw KadaiAPIError.decoding
        }
    }

    public func fetchSync(calendarStart: String?, calendarEnd: String?) async throws -> SyncResponse {
        let q = [
            URLQueryItem(name: "calendar_start", value: calendarStart),
            URLQueryItem(name: "calendar_end", value: calendarEnd),
        ]
        let (data, http) = try await perform(makeRequest(path: "api/ios/sync", query: q))
        try check(http)
        return try decode(SyncResponse.self, from: data)
    }

    public func send(_ mutation: PendingMutation) async throws {
        let id = mutation.assignmentId
        let route: (String, String)
        switch mutation.action {
        case .done: route = ("done", "PUT")
        case .undone: route = ("done", "DELETE")
        case .mute: route = ("mute", "PUT")
        case .unmute: route = ("mute", "DELETE")
        }
        let suffix = route.0
        let method = route.1
        let (_, http) = try await perform(makeRequest(path: "api/assignments/\(id)/\(suffix)", method: method))
        try check(http)
    }

    public func fetchWidgetSummary() async throws -> WidgetSummary {
        let (data, http) = try await perform(makeRequest(path: "api/ios/widget-summary"))
        try check(http)
        return try decode(WidgetSummary.self, from: data)
    }

    public func fetchSyllabusBundle(ifNoneMatch etag: String?) async throws -> SyllabusBundle? {
        var req = makeRequest(path: "api/ios/syllabus-bundle")
        if let etag { req.setValue("\"\(etag)\"", forHTTPHeaderField: "If-None-Match") }
        let (data, http) = try await perform(req)
        if http.statusCode == 304 { return nil }
        try check(http)
        return try decode(SyllabusBundle.self, from: data)
    }
}
