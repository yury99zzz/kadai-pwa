import XCTest
@testable import KadaiCore

final class QuizTests: XCTestCase {
    private func question(_ json: String) throws -> QuizQuestion {
        try XCTUnwrap(QuizQuestion(try JSONValue.parse(json)))
    }

    private func choice(body: String = "<p>どれ？</p>") throws -> QuizQuestion {
        try question("""
        {"position":0,"question_number":1,"item":{"id":"q1","item_body":"\(body)","interaction_type":{"slug":"choice"},
         "interaction_data":{"choices":[{"id":"a","item_body":"<p>A</p>"},{"id":"b","item_body":"B"}]}}}
        """)
    }

    func testAnswersAndUnanswered() throws {
        let q = try choice()
        XCTAssertEqual(q.choices.map(\.id), ["a", "b"])
        XCTAssertFalse(QuizAnswers.hasResponse(q, nil))
        XCTAssertFalse(QuizAnswers.hasResponse(q, .null))
        XCTAssertTrue(QuizAnswers.hasResponse(q, .string("a")))
        XCTAssertEqual(QuizAnswers.unansweredNumbers([q], [:]), [1])
        XCTAssertEqual(QuizAnswers.toggleMulti(.array([.string("a")]), "a"), .array([]))
        XCTAssertEqual(QuizAnswers.move(["a", "b"], 1, -1), ["b", "a"])
        let blank = QuizAnswers.setBlank(.array([]), "x", "答え")
        XCTAssertEqual(QuizAnswers.blankValue(blank, "x"), "答え")
        XCTAssertEqual(QuizAnswers.setBlank(blank, "x", ""), .array([]))
        let cat = QuizAnswers.setCategory(nil, order: ["c1", "c2"], item: "d", to: "c2")
        XCTAssertEqual(QuizAnswers.categoryOf(cat, "d"), "c2")
    }

    func testEssayHTML() {
        XCTAssertEqual(QuizAnswers.textToHTML("a<b\n\nc"), "<p>a&lt;b</p><p><br></p><p>c</p>")
        XCTAssertEqual(QuizAnswers.htmlToText("<p>a&lt;b</p><p><br></p><p>c</p>"), "a<b\n\nc")
        XCTAssertFalse(QuizAnswers.hasFormatting("<p>x<br></p>"))
        XCTAssertTrue(QuizAnswers.hasFormatting("<p><strong>x</strong></p>"))
    }

    func testSubmitBody() throws {
        let q = try choice()
        let body = QuizAnswers.submitBody([q], [0: .string("b")], quizSessionId: "77", browserSessionId: "s", nowMilliseconds: 1_000)
        XCTAssertEqual(body["submission_source"] as? String, "browser_session_id:s")
        let first = try XCTUnwrap((body["session_item_responses"] as? [[String: Any]])?.first)
        XCTAssertEqual(first["id"] as? String, "77_0")
        XCTAssertEqual(first["itemId"] as? String, "q1")
        XCTAssertEqual(first["clientTimestamp"] as? Int, 1_000)
        let data = try JSONSerialization.data(withJSONObject: body)
        XCTAssertTrue(String(decoding: data, as: UTF8.self).contains("\"position\":0"))
    }

    func testClassicSubmitBody() throws {
        let session = ClassicQuizSession(try JSONValue.parse("""
        {"submission":{"id":5,"attempt":2,"workflow_state":"untaken"},"fingerprint":"f","responses":{"0":"11"},
         "items":[{"position":0,"question_number":1,"item":{"id":"101","item_body":"","interaction_type":{"slug":"choice"},
           "interaction_data":{},"properties":{"classic_type":"multiple_choice_question"}}}]}
        """))
        XCTAssertEqual(session.responses[0], .string("11"))
        XCTAssertFalse(session.isCompleted)
        let body = session.submitBody(session.responses)
        let answers = try XCTUnwrap(body["answers"] as? [[String: Any]])
        XCTAssertEqual(answers.first?["id"] as? Int, 101)
        XCTAssertEqual(answers.first?["answer"] as? Int, 11)
    }

    func testIdentityIgnoresImageSignatures() throws {
        let a = try choice(body: "<img src='https://x.cloudfront.net/i.png?Signature=1&Expires=2'>")
        let b = try choice(body: "<img src='https://x.cloudfront.net/i.png?Signature=9&Expires=8'>")
        let c = try choice(body: "<img src='https://x.cloudfront.net/other.png?Signature=1&Expires=2'>")
        XCTAssertEqual(QuizIdentity.identity(a), QuizIdentity.identity(b))
        XCTAssertNotEqual(QuizIdentity.identity(a), QuizIdentity.identity(c))
        XCTAssertTrue(QuizIdentity.isComplete([a], expected: 1))
        XCTAssertFalse(QuizIdentity.isComplete([a], expected: 2))
    }

    func testDraftKeepsOnlyUnchangedQuestions() throws {
        let db = try LocalDatabase.inMemory()
        let q = try choice()
        try db.saveQuizDraft(assignmentId: "assignment:1", kind: "new", attemptKey: "s", questions: [q], values: [0: .string("a")])
        XCTAssertEqual(try db.quizDraft(assignmentId: "assignment:1", attemptKey: "s", questions: [q]), [0: .string("a")])
        let changed = try choice(body: "<p>別の問題</p>")
        XCTAssertEqual(try db.quizDraft(assignmentId: "assignment:1", attemptKey: "s", questions: [changed]), [:])
        try db.clearQuizDraft(assignmentId: "assignment:1", attemptKey: "s")
        XCTAssertEqual(try db.quizDraft(assignmentId: "assignment:1", attemptKey: "s", questions: [q]), [:])
    }

    func testResultDetail() throws {
        let q = try choice()
        let r = try XCTUnwrap(QuizItemResult(try JSONValue.parse("""
        {"position":0,"score":0,"points_possible":1,"scored_data":{"correct":false,
         "value":{"a":{"result_score":1,"user_responded":false},"b":{"result_score":0,"user_responded":true}}}}
        """)))
        XCTAssertEqual(r.detail(q), [QuizDetailLine(label: "", mine: "B", correct: "A", ok: false)])
    }

    func testOriginsAndLinks() {
        XCTAssertEqual(try NqClient.allowedOrigin("https://nu.quiz-lti-hnd-prod.instructure.com/x"), "https://nu.quiz-lti-hnd-prod.instructure.com")
        XCTAssertThrowsError(try NqClient.allowedOrigin("http://a.instructure.com"))
        XCTAssertThrowsError(try NqClient.allowedOrigin("https://a.instructure.com.example.com"))
        XCTAssertThrowsError(try NqClient.allowedOrigin("https://instructure.com@example.com"))
        XCTAssertEqual(NqClient.nextLink(#"<https://a.instructure.com/p?page=2>; rel="next""#), "https://a.instructure.com/p?page=2")
    }

    func testInfoTexts() {
        let info = QuizInfo(kind: "new", available: true, attempts: .init(max: 1, completed: 0, remaining: 1), timeLimitSeconds: 5400)
        XCTAssertEqual(info.rows[0].value, "1回のみ")
        XCTAssertEqual(info.rows[1].value, "1時間30分")
        XCTAssertEqual(info.warnings.first?.level, .danger)
    }
}
