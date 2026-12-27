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

    private func wire(_ body: [String: Any]) throws -> JSONValue {
        try JSONDecoder().decode(JSONValue.self, from: JSONSerialization.data(withJSONObject: body))
    }

    func testSampleItemFormats() throws {
        let choices = #"{"choices":[{"id":"1"},{"id":"2"}]}"#
        let cases: [(String, String, JSONValue, String)] = [
            ("choice", choices, .string("1"), #""1""#),
            ("multi-answer", choices, QuizAnswers.toggleMulti(nil, "2"), #"["2"]"#),
            ("true-false", #"{"true_choice":"T","false_choice":"F"}"#, .bool(false), "false"),
            ("ordering", #"{"choices":{"1":{"id":"1"},"2":{"id":"2"}},"shuffled_order":["2","1"]}"#,
             .array(QuizAnswers.move(["2", "1"], 1, -1).map { .string($0) }), #"["1","2"]"#),
            ("matching", #"{"questions":[{"id":"q"}],"answers":["A"]}"#,
             QuizAnswers.setMatch(nil, "q", "A"), #"{"q":"A"}"#),
            ("categorization", #"{"category_order":["c"],"categories":{"c":{"id":"c"}},"distractors":{"d":{"id":"d"}}}"#,
             QuizAnswers.setCategory(nil, order: ["c"], item: "d", to: "c"),
             #"[{"id":"c","type":"ArrayText","value":["d"]}]"#),
            ("rich-fill-blank", #"{"blanks":[{"id":"b","answer_type":"dropdown","choices":[{"id":"1"}]}]}"#,
             QuizAnswers.setBlank(nil, "b", "1"), #"[{"id":"b","type":"Text","value":"1"}]"#),
            ("fill-blank", #"{"blanks":[{"id":"b","answer_type":"openEntry"}]}"#,
             QuizAnswers.setBlank(nil, "b", "X"), #"[{"id":"b","type":"Text","value":"X"}]"#),
            ("numeric", "{}", .string("0"), #""0""#),
            ("formula", "{}", .string("1"), #""1""#),
            ("essay", #"{"rce":true}"#, .string(QuizAnswers.textToHTML("X")), #""<p>X</p>""#),
            ("hot-spot", #"{"image_url":"https://example.invalid/x","hotspots_count":1}"#,
             QuizAnswers.addPoint(nil, .init(x: 0.25, y: 0.5), count: 1), #"{"x":0.25,"y":0.5}"#)
        ]
        for (slug, data, value, expected) in cases {
            let q = try question("""
            {"position":3,"stimulus":{"title":"共通","body":"本文"},"item":{"id":"7",
             "interaction_type":{"slug":"\(slug)"},"interaction_data":\(data)}}
            """)
            XCTAssertEqual(q.slug, slug)
            XCTAssertEqual(q.stimulusBody, "本文")
            XCTAssertTrue(q.isAnswerable, slug)
            switch slug {
            case "choice", "multi-answer": XCTAssertEqual(q.choices.map(\.id), ["1", "2"])
            case "ordering": XCTAssertEqual(q.choices.map(\.id), ["2", "1"])
            case "true-false": XCTAssertEqual(q.falseLabel, "F")
            case "matching": XCTAssertEqual(q.matchingAnswers, ["A"])
            case "categorization": XCTAssertEqual(q.distractors.first?.id, "d")
            case "rich-fill-blank": XCTAssertEqual(q.blanks.first?.choices.first?.id, "1")
            case "fill-blank": XCTAssertEqual(q.blanks.first?.answerType, "openEntry")
            case "hot-spot": XCTAssertEqual(q.imageURL, "https://example.invalid/x")
            default: break
            }
            XCTAssertTrue(QuizAnswers.hasResponse(q, value), slug)
            let body = QuizAnswers.submitBody([q], [3: value], quizSessionId: "1", browserSessionId: "s", nowMilliseconds: 0)
            let response = try XCTUnwrap(try wire(body)["session_item_responses"]?.arrayValue?.first)
            XCTAssertEqual(response["userResponse"]?["value"], try JSONValue.parse(expected), slug)
        }
        for slug in ["file-upload", "brand-new-type"] {
            let q = try question("""
            {"position":0,"item":{"id":"7","interaction_type":{"slug":"\(slug)"}}}
            """)
            XCTAssertEqual(QuizAnswers.unsupported([q]).map(\.slug), [slug])
        }
    }

    func testClassicFormats() throws {
        let blank = QuizAnswers.setBlank(nil, "b", "11")
        let cases: [(String, String, JSONValue, String)] = [
            ("multiple_choice", "choice", .string("11"), "11"),
            ("true_false", "choice", .string("11"), "11"),
            ("multiple_answers", "multi-answer", .array([.string("11"), .string("12")]), "[11,12]"),
            ("numerical", "numeric", .string("0"), #""0""#),
            ("short_answer", "essay", .string("X"), #""X""#),
            ("essay", "essay", .string("<p>X</p>"), #""<p>X</p>""#),
            ("fill_in_multiple_blanks", "rich-fill-blank", blank, #"{"b":"11"}"#),
            ("multiple_dropdowns", "rich-fill-blank", blank, #"{"b":11}"#),
            ("text_only", "no-interaction", .null, "null")
        ]
        for (kind, slug, value, expected) in cases {
            let session = ClassicQuizSession(try JSONValue.parse("""
            {"submission":{"id":5,"attempt":1},"items":[{"position":0,"item":{"id":"7",
             "interaction_type":{"slug":"\(slug)"},"properties":{"classic_type":"\(kind)_question"},
             "interaction_data":{"choices":[{"id":"11"},{"id":"12"}],"blanks":[{"id":"b"}]}}}]}
            """))
            let q = try XCTUnwrap(session.questions.first)
            XCTAssertEqual(q.classicType, kind + "_question")
            XCTAssertEqual(q.slug, slug)
            XCTAssertTrue(q.isAnswerable, kind)
            XCTAssertEqual(q.isQuestion, kind != "text_only")
            let body = session.submitBody(q.isQuestion ? [0: value] : [:])
            let answers = try XCTUnwrap(try wire(body)["answers"]?.arrayValue)
            if q.isQuestion {
                XCTAssertTrue(QuizAnswers.hasResponse(q, value), kind)
                XCTAssertEqual(answers.first?["answer"], try JSONValue.parse(expected), kind)
            } else {
                XCTAssertTrue(answers.isEmpty)
            }
        }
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
