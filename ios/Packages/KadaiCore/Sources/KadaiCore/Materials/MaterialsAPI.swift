import Foundation

extension URLSessionKadaiAPI {
    public func fetchCourses() async throws -> [CourseInfo] {
        let (data, http) = try await perform(makeRequest(path: "api/courses"))
        try check(http)
        return try decode([CourseInfo].self, from: data)
    }

    public func updateMyCourses(courseIds: [Int]) async throws -> [CourseInfo] {
        var req = makeRequest(path: "api/me/courses", method: "PUT")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(UpdateCoursesBody(courseIds: courseIds))
        let (data, http) = try await perform(req)
        try check(http)
        return try decode([CourseInfo].self, from: data)
    }

    public func fetchCourseMaterials(courseId: Int) async throws -> CourseMaterialsResponse {
        var req = makeRequest(path: "api/courses/\(courseId)/materials")
        req.timeoutInterval = 30
        let (data, http) = try await perform(req)
        try check(http)
        return try decode(CourseMaterialsResponse.self, from: data)
    }

    /// サーバーに保存済みのコピーだけを見る（Canvas には問い合わせない）。
    public func fetchLatestMaterials() async throws -> [LatestMaterial] {
        let (data, http) = try await perform(makeRequest(path: "api/materials/latest"))
        try check(http)
        return try decode([LatestMaterial].self, from: data)
    }

    public func fetchTextbooks() async throws -> [TextbookInfo] {
        let (data, http) = try await perform(makeRequest(path: "api/textbooks"))
        try check(http)
        return try decode([TextbookInfo].self, from: data)
    }

    /// ページラベルキーや「本文の単語（出てくる順）」などの日本語キーを変質させないため、標準 JSONDecoder で読む。
    public func fetchTextbookAnswers(name: String) async throws -> [String: [String: [String]]] {
        let req = makeRequest(
            path: "api/textbooks/answers",
            query: [URLQueryItem(name: "name", value: name)]
        )
        let (data, http) = try await perform(req)
        try check(http)
        do {
            return try JSONDecoder().decode([String: [String: [String]]].self, from: data)
        } catch {
            KadaiAPIError.lastDecodingDetail = "TextbookAnswers: \(error)"
            throw KadaiAPIError.decoding
        }
    }

    /// `extra`・`textbooks`・`references` の日本語キーをそのまま保持するため、明示的 CodingKeys + 標準 JSONDecoder で読む。
    public func fetchSyllabusDetail(year: Int, code: String) async throws -> SyllabusDetail {
        let encodedCode = code.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? code
        let (data, http) = try await perform(makeRequest(path: "api/syllabus/\(year)/\(encodedCode)"))
        try check(http)
        do {
            return try JSONDecoder().decode(SyllabusDetail.self, from: data)
        } catch {
            KadaiAPIError.lastDecodingDetail = "SyllabusDetail: \(error)"
            throw KadaiAPIError.decoding
        }
    }

    /// URLSessionDownloadTask でディスクへ直接ストリーミングするための認証付きリクエストを作る。
    public func materialDownloadRequest(for ref: MaterialDocumentRef) -> URLRequest {
        var req: URLRequest
        switch ref.kind {
        case .textbook:
            req = makeRequest(
                path: "api/textbooks/file",
                query: [URLQueryItem(name: "name", value: ref.name)]
            )
            req.timeoutInterval = 600
        case .unblocked:
            req = makeRequest(path: "api/unblocked/\(ref.remoteId ?? 0)")
            req.timeoutInterval = 120
        case .backup:
            req = makeRequest(path: "api/backups/\(ref.remoteId ?? 0)")
            req.timeoutInterval = 120
        case .material:
            req = makeRequest(path: "api/materials/\(ref.remoteId ?? 0)")
            req.timeoutInterval = 120
        }
        return req
    }
}
