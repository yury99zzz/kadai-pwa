import Foundation

extension URLSessionKadaiAPI {
    private struct ErrorDetailBody: Decodable {
        var detail: String?
    }

    private func parseServerDetail(from data: Data, status: Int) -> SubmissionAPIError {
        if let body = try? JSONDecoder().decode(ErrorDetailBody.self, from: data),
           let detail = body.detail?.trimmingCharacters(in: .whitespacesAndNewlines),
           !detail.isEmpty {
            return .serverMessage(status: status, detail: detail)
        }
        return .serverMessage(status: status, detail: "サーバーエラー（HTTP \(status)）")
    }

    private func performChecked(_ req: URLRequest) async throws -> Data {
        do {
            let (data, http) = try await perform(req)
            if http.statusCode == 401 {
                throw SubmissionAPIError.unauthorized
            }
            guard (200..<300).contains(http.statusCode) else {
                throw parseServerDetail(from: data, status: http.statusCode)
            }
            return data
        } catch let e as SubmissionAPIError {
            throw e
        } catch let e as KadaiAPIError {
            switch e {
            case .unauthorized:
                throw SubmissionAPIError.unauthorized
            case .network:
                throw SubmissionAPIError.network
            case .http(let code):
                throw SubmissionAPIError.serverMessage(status: code, detail: "サーバーエラー（HTTP \(code)）")
            case .decoding:
                throw SubmissionAPIError.decoding
            }
        }
    }

    private func decodeSubmission<T: Decodable>(_ type: T.Type, from data: Data) throws -> T {
        do {
            return try decode(type, from: data)
        } catch {
            throw SubmissionAPIError.decoding
        }
    }

    public func fetchCanvasLink() async throws -> CanvasLinkStatus {
        let data = try await performChecked(makeRequest(path: "api/me/canvas"))
        return try decodeSubmission(CanvasLinkStatus.self, from: data)
    }

    public func submitAssignmentPDFs(assignmentId: String, files: [PDFUploadFile]) async throws -> SubmitResult {
        let (contentType, body): (String, Data)
        do {
            (contentType, body) = try MultipartFormData.build(files: files)
        } catch let err as SubmissionValidationError {
            throw SubmissionAPIError.validation(err)
        }

        let encoded = assignmentId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? assignmentId
        var req = makeRequest(path: "api/assignments/\(encoded)/submit", method: "POST")
        req.timeoutInterval = 60
        req.setValue(contentType, forHTTPHeaderField: "Content-Type")
        req.httpBody = body

        let data = try await performChecked(req)
        return try decodeSubmission(SubmitResult.self, from: data)
    }

    public func fetchSchedule(assignmentId: String) async throws -> ScheduleState {
        let encoded = assignmentId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? assignmentId
        let data = try await performChecked(makeRequest(path: "api/assignments/\(encoded)/schedule-submit"))
        return try decodeSubmission(ScheduleState.self, from: data)
    }

    public func createSchedule(assignmentId: String, files: [PDFUploadFile]) async throws -> ScheduleState {
        let (contentType, body): (String, Data)
        do {
            (contentType, body) = try MultipartFormData.build(files: files)
        } catch let err as SubmissionValidationError {
            throw SubmissionAPIError.validation(err)
        }

        let encoded = assignmentId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? assignmentId
        var req = makeRequest(path: "api/assignments/\(encoded)/schedule-submit", method: "POST")
        req.timeoutInterval = 60
        req.setValue(contentType, forHTTPHeaderField: "Content-Type")
        req.httpBody = body

        let data = try await performChecked(req)
        return try decodeSubmission(ScheduleState.self, from: data)
    }

    public func cancelSchedule(assignmentId: String) async throws -> ScheduleState {
        let encoded = assignmentId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? assignmentId
        let req = makeRequest(path: "api/assignments/\(encoded)/schedule-submit", method: "DELETE")
        let data = try await performChecked(req)
        return try decodeSubmission(ScheduleState.self, from: data)
    }

    /// 課題の詳細の accepts_upload（Canvas がファイルの提出を受け付けるか）。まだ分からない時は false。
    public func fetchAcceptsUpload(assignmentId: String) async throws -> Bool {
        struct Detail: Decodable {
            var accepts: Bool?
            enum CodingKeys: String, CodingKey { case accepts = "acceptsUpload" }
        }
        let encoded = assignmentId.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? assignmentId
        let data = try await performChecked(makeRequest(path: "api/assignments/\(encoded)"))
        return try decodeSubmission(Detail.self, from: data).accepts ?? false
    }

    public func fetchPendingAssignmentsForShare() async throws -> [PendingAssignmentSummary] {
        let req = makeRequest(
            path: "api/assignments",
            query: [URLQueryItem(name: "status", value: "pending")]
        )
        let data = try await performChecked(req)
        return try decodeSubmission([PendingAssignmentSummary].self, from: data)
    }
}
