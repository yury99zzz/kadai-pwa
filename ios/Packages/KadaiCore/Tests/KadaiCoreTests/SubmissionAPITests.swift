import Foundation
import XCTest
@testable import KadaiCore

private final class MockURLProtocol: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var handler: ((URLRequest) throws -> (HTTPURLResponse, Data))?

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let handler = Self.handler else {
            client?.urlProtocol(self, didFailWithError: URLError(.badServerResponse))
            return
        }
        do {
            let (resp, data) = try handler(request)
            client?.urlProtocol(self, didReceive: resp, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        } catch {
            client?.urlProtocol(self, didFailWithError: error)
        }
    }

    override func stopLoading() {}
}

final class SubmissionAPITests: XCTestCase {
    private let samplePDF = Data("%PDF-1.4\n%test\n".utf8)

    private func makeMockAPI() -> URLSessionKadaiAPI {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.protocolClasses = [MockURLProtocol.self]
        let session = URLSession(configuration: cfg)
        return URLSessionKadaiAPI(
            baseURL: URL(string: "https://kadai.example.com")!,
            session: session,
            tokenProvider: { "bearer-test-token" }
        )
    }

    private func requestBodyBytes(_ req: URLRequest) -> Data {
        if let body = req.httpBody { return body }
        guard let stream = req.httpBodyStream else { return Data() }
        stream.open()
        defer { stream.close() }
        var out = Data()
        let buf = UnsafeMutablePointer<UInt8>.allocate(capacity: 4096)
        defer { buf.deallocate() }
        while stream.hasBytesAvailable {
            let n = stream.read(buf, maxLength: 4096)
            if n > 0 { out.append(buf, count: n) } else { break }
        }
        return out
    }

    func testMultipartFormDataEncodesJapaneseFilenameAndBoundaries() throws {
        let name = "31356－第２回－Ｎｏ．１.pdf"
        let (ct, body) = try MultipartFormData.build(
            files: [PDFUploadFile(name: name, data: samplePDF)],
            boundary: "Boundary123"
        )
        XCTAssertEqual(ct, "multipart/form-data; boundary=Boundary123")

        let text = String(decoding: body, as: UTF8.self)
        XCTAssertTrue(text.contains("--Boundary123\r\n"))
        XCTAssertTrue(text.contains("name=\"files\"; filename=\"\(name)\"; filename*=UTF-8''31356"))
        XCTAssertTrue(text.contains("Content-Type: application/pdf\r\n\r\n%PDF-1.4"))
        XCTAssertTrue(text.hasSuffix("--Boundary123--\r\n"))
    }

    func testMultipartValidationRejectsInvalidInputs() {
        XCTAssertThrowsError(try MultipartFormData.validate([])) { err in
            XCTAssertEqual(err as? SubmissionValidationError, .empty)
        }

        let tooMany = (1...21).map { PDFUploadFile(name: "f\($0).pdf", data: samplePDF) }
        XCTAssertThrowsError(try MultipartFormData.validate(tooMany)) { err in
            XCTAssertEqual(err as? SubmissionValidationError, .tooManyFiles(max: 20))
        }

        let bigData = Data("%PDF-".utf8) + Data(repeating: 0x41, count: MultipartFormData.maxTotalBytes)
        XCTAssertThrowsError(try MultipartFormData.validate([PDFUploadFile(name: "big.pdf", data: bigData)])) { err in
            XCTAssertEqual(err as? SubmissionValidationError, .tooLarge(maxBytes: MultipartFormData.maxTotalBytes))
        }

        XCTAssertThrowsError(try MultipartFormData.validate([PDFUploadFile(name: "img.pdf", data: Data("PNG!".utf8))])) { err in
            XCTAssertEqual(err as? SubmissionValidationError, .invalidPDF(name: "img.pdf"))
        }

        XCTAssertThrowsError(try MultipartFormData.validate([PDFUploadFile(name: "../bad.pdf", data: samplePDF)])) { err in
            XCTAssertEqual(err as? SubmissionValidationError, .invalidFileName(name: "../bad.pdf"))
        }

        XCTAssertThrowsError(try MultipartFormData.validate([PDFUploadFile(name: "note.txt", data: samplePDF)])) { err in
            XCTAssertEqual(err as? SubmissionValidationError, .invalidFileName(name: "note.txt"))
        }
    }

    func testStudentNumberStoreValidationAndPersistence() {
        let storage = SharedStorage(service: "com.yury99zzz.kadai.student.\(UUID().uuidString)", useKeychain: false)
        let store = StudentNumberStore(storage: storage)
        XCTAssertEqual(store.load(), "")

        store.save("abcde")
        XCTAssertEqual(store.load(), "")

        store.save(" 31356 ")
        XCTAssertEqual(store.load(), "31356")

        store.save("")
        XCTAssertEqual(store.load(), "")
    }

    func testSubmissionModelsDecoding() throws {
        let linkAdminJSON = """
        {"available":true,"linked":false,"status":null,"expires_at":null,"admin_token":true,"token_page_url":"https://nu.instructure.com/profile/settings"}
        """
        let linkAdmin = try KadaiJSON.decoder.decode(CanvasLinkStatus.self, from: Data(linkAdminJSON.utf8))
        XCTAssertTrue(linkAdmin.canSubmitDirectly)

        let linkInvalidJSON = """
        {"available":true,"linked":true,"status":"invalid","expires_at":"2027-01-01T00:00:00Z","admin_token":false}
        """
        let linkInvalid = try KadaiJSON.decoder.decode(CanvasLinkStatus.self, from: Data(linkInvalidJSON.utf8))
        XCTAssertFalse(linkInvalid.canSubmitDirectly)

        let submitJSON = """
        {"submitted_files":2,"submitted_at":"2026-12-17T09:10:00Z"}
        """
        let submit = try KadaiJSON.decoder.decode(SubmitResult.self, from: Data(submitJSON.utf8))
        XCTAssertEqual(submit.submittedFiles, 2)

        let schedJSON = """
        {"status":"pending","submit_at":"2026-12-18T00:00:05Z","attempts":1,"last_error":null,"finished_at":null,"file_names":["31356－第２回.pdf"]}
        """
        let sched = try KadaiJSON.decoder.decode(ScheduleState.self, from: Data(schedJSON.utf8))
        XCTAssertEqual(sched.status, .pending)
        XCTAssertTrue(sched.status.isActive)
        XCTAssertEqual(sched.fileNames, ["31356－第２回.pdf"])

        let schedMinJSON = """
        {"status":"none"}
        """
        let schedMin = try KadaiJSON.decoder.decode(ScheduleState.self, from: Data(schedMinJSON.utf8))
        XCTAssertEqual(schedMin.status, .none)
        XCTAssertEqual(schedMin.attempts, 0)
        XCTAssertEqual(schedMin.fileNames, [])

        let pendingJSON = """
        [{"id":"assignment:10","course_id":1,"course_name":"構造力学及び演習Ⅱ(4Q)","type":"assignment","title":"第０２回授業内演習","due_at":"2026-12-20T14:59:00Z","unlock_at":null,"html_url":null,"form_urls":[],"done":false,"done_by_canvas":false,"canvas_unsubmitted":false,"muted":false,"is_past":false,"quiz_kind":null}]
        """
        let pending = try KadaiJSON.decoder.decode([PendingAssignmentSummary].self, from: Data(pendingJSON.utf8))
        XCTAssertEqual(pending.count, 1)
        XCTAssertEqual(pending[0].submissionKind, .exercise(lecture: 2))
    }

    func testMockSubmissionEndpointsAndErrorDetail() async throws {
        let api = makeMockAPI()

        MockURLProtocol.handler = { req in
            XCTAssertEqual(req.value(forHTTPHeaderField: "Authorization"), "Bearer bearer-test-token")
            let path = req.url?.path.removingPercentEncoding ?? req.url?.path ?? ""
            if path == "/api/assignments/assignment:10/submit" {
                XCTAssertEqual(req.httpMethod, "POST")
                let bodyText = String(decoding: self.requestBodyBytes(req), as: UTF8.self)
                XCTAssertTrue(bodyText.contains("31356－Ｎｏ．１.pdf"))
                let resp = HTTPURLResponse(url: req.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
                return (resp, Data("{\"submitted_files\":1,\"submitted_at\":\"2026-12-17T09:10:00Z\"}".utf8))
            }
            if path == "/api/assignments/assignment:20/schedule-submit" {
                let status = req.httpMethod == "POST" ? 201 : 200
                let state = req.httpMethod == "DELETE" ? "cancelled" : "pending"
                let resp = HTTPURLResponse(url: req.url!, statusCode: status, httpVersion: nil, headerFields: nil)!
                return (resp, Data("{\"status\":\"\(state)\",\"file_names\":[\"31356－第３回.pdf\"]}".utf8))
            }
            if path == "/api/assignments/assignment:30/schedule-submit" {
                let resp = HTTPURLResponse(url: req.url!, statusCode: 400, httpVersion: nil, headerFields: nil)!
                return (resp, Data("{\"detail\":\"予約は同時に5件までです\"}".utf8))
            }
            let resp = HTTPURLResponse(url: req.url!, statusCode: 400, httpVersion: nil, headerFields: nil)!
            return (resp, Data("{\"detail\":\"予期しないパス: \(req.url?.absoluteString ?? "nil")\"}".utf8))
        }

        let res = try await api.submitAssignmentPDFs(
            assignmentId: "assignment:10",
            files: [PDFUploadFile(name: "31356－Ｎｏ．１.pdf", data: samplePDF)]
        )
        XCTAssertEqual(res.submittedFiles, 1)

        let created = try await api.createSchedule(
            assignmentId: "assignment:20",
            files: [PDFUploadFile(name: "31356－第３回.pdf", data: samplePDF)]
        )
        XCTAssertEqual(created.status, .pending)

        let cancelled = try await api.cancelSchedule(assignmentId: "assignment:20")
        XCTAssertEqual(cancelled.status, .cancelled)

        do {
            _ = try await api.createSchedule(
                assignmentId: "assignment:30",
                files: [PDFUploadFile(name: "31356－第３回.pdf", data: samplePDF)]
            )
            XCTFail("エラーになるはず")
        } catch let err as SubmissionAPIError {
            XCTAssertEqual(err, .serverMessage(status: 400, detail: "予約は同時に5件までです"))
            XCTAssertEqual(err.errorDescription, "予約は同時に5件までです")
        }
    }

    func testShareOrderPutsUpcomingFirstAndOverdueLast() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        func make(_ id: String, _ hours: Double?) -> PendingAssignmentSummary {
            PendingAssignmentSummary(
                id: id, courseId: 1, courseName: "構造力学", type: "assignment", title: id,
                dueAt: hours.map { now.addingTimeInterval($0 * 3600) }
            )
        }
        let items = [make("old", -500), make("recent", -2), make("none", nil), make("far", 90), make("near", 3)]
        let ordered = PendingAssignmentSummary.orderedForShare(items, now: now).map(\.id)
        XCTAssertEqual(ordered, ["near", "far", "none", "recent", "old"])
    }
}
