import XCTest
@testable import KadaiCore

private final class PathRecorder: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var paths: [String] = []

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        Self.paths.append(request.url!.path)
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data("{}".utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

/// 課題の ID は「assignment:5」の形。URL に入れる前にエンコードすると二重になり、サーバーで「見つからない」になる。
final class AssignmentPathTests: XCTestCase {
    func testAssignmentIdReachesServerUnchanged() async throws {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [PathRecorder.self]
        let api = URLSessionKadaiAPI(
            baseURL: URL(string: "https://example.invalid")!,
            session: URLSession(configuration: config),
            tokenProvider: { "t" }
        )
        PathRecorder.paths = []

        try await api.send(PendingMutation(id: 1, assignmentId: "assignment:5", action: .done, createdAt: Date()))
        _ = try await api.fetchAcceptsUpload(assignmentId: "assignment:5")

        XCTAssertEqual(PathRecorder.paths, ["/api/assignments/assignment:5/done", "/api/assignments/assignment:5"])
    }
}
