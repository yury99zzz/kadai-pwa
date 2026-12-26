import Foundation

/// サーバーが理由を付けて断った時（「終わりの時刻が始まりより前です」など）。画面にはこの言葉を出す。
public struct ServerMessage: Error, Equatable, Sendable {
    public let status: Int
    public let text: String

    public init(status: Int, text: String) {
        self.status = status
        self.text = text
    }

    /// FastAPI の `{"detail": …}` を、人が読む 1 文にする。読めなければ nil。
    static func parse(_ data: Data) -> String? {
        guard let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return nil }
        if let text = object["detail"] as? String { return text }
        guard let list = object["detail"] as? [[String: Any]] else { return nil }
        let messages = list.compactMap { $0["msg"] as? String }
            .map { $0.replacingOccurrences(of: "Value error, ", with: "") }
        return messages.isEmpty ? nil : messages.joined(separator: "、")
    }
}

extension URLSessionKadaiAPI {
    /// 画面から直接呼ぶ読み書き。401 は `.unauthorized`、ほかの失敗はサーバーの言葉を持つ `ServerMessage`。
    func call(
        _ path: String, method: String = "GET", query: [URLQueryItem] = [], json: Data? = nil,
        timeout: TimeInterval = 20
    ) async throws -> Data {
        var req = makeRequest(path: path, query: query, method: method)
        req.timeoutInterval = timeout
        if let json {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = json
        }
        let (data, http) = try await perform(req)
        if http.statusCode == 401 { throw KadaiAPIError.unauthorized }
        if !(200..<300).contains(http.statusCode) {
            if let text = ServerMessage.parse(data) { throw ServerMessage(status: http.statusCode, text: text) }
            throw KadaiAPIError.http(http.statusCode)
        }
        return data
    }

    func get<T: Decodable>(_ type: T.Type, _ path: String, query: [URLQueryItem] = [], timeout: TimeInterval = 20) async throws -> T {
        try decode(type, from: try await call(path, query: query, timeout: timeout))
    }
}
