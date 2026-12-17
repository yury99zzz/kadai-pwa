import XCTest
@testable import KadaiCore

final class SubmissionNamingTests: XCTestCase {
    let course = "構造力学及び演習Ⅱ(3Q)"

    func testKadaiTitles1to20() {
        for n in 1...20 {
            let title = "課題Ｎｏ．" + SubmissionNaming.toFullWidthNumber(n)
            XCTAssertEqual(SubmissionNaming.parseSubmission(courseName: course, title: title, type: "assignment"), .kadai(no: n))
        }
    }

    func testExerciseWithZeroPaddedFullWidth() {
        XCTAssertEqual(SubmissionNaming.parseSubmission(courseName: course, title: "第０２回授業内演習", type: "assignment"), .exercise(lecture: 2))
    }

    func testHalfWidthAndSpaceVariants() {
        XCTAssertEqual(SubmissionNaming.parseSubmission(courseName: course, title: "第12回 授業内演習", type: "assignment"), .exercise(lecture: 12))
        XCTAssertEqual(SubmissionNaming.parseSubmission(courseName: course, title: "課題No.3", type: "assignment"), .kadai(no: 3))
        XCTAssertEqual(SubmissionNaming.parseSubmission(courseName: course, title: "課題\u{3000}Ｎｏ．４", type: "assignment"), .kadai(no: 4))
    }

    func testNotTargets() {
        XCTAssertNil(SubmissionNaming.parseSubmission(courseName: course, title: "修正版　公式集確認テスト（3）②　２点で合格", type: "quiz"))
        XCTAssertNil(SubmissionNaming.parseSubmission(courseName: course, title: "課題Ｎｏ．１", type: "quiz"))
        XCTAssertNil(SubmissionNaming.parseSubmission(courseName: course, title: "レポート課題", type: "assignment"))
        XCTAssertNil(SubmissionNaming.parseSubmission(courseName: "測量学(3Q)", title: "課題Ｎｏ．１", type: "assignment"))
    }

    func testExerciseTwoOrMorePagesGetNumberSuffix() {
        XCTAssertEqual(
            SubmissionNaming.buildFileNames(studentNumber: "31356", kind: .exercise(lecture: 3), count: 2),
            ["31356－第３回－Ｎｏ．１", "31356－第３回－Ｎｏ．２"]
        )
    }

    func testExerciseSinglePageHasNoSuffix() {
        XCTAssertEqual(SubmissionNaming.buildFileNames(studentNumber: "31356", kind: .exercise(lecture: 3), count: 1), ["31356－第３回"])
        XCTAssertEqual(SubmissionNaming.buildPDFFileNames(studentNumber: "31356", kind: .exercise(lecture: 3), count: 1), ["31356－第３回.pdf"])
    }

    func testTwoDigitNumbersAreFullWidth() {
        let names = SubmissionNaming.buildFileNames(studentNumber: "31356", kind: .exercise(lecture: 12), count: 10)
        XCTAssertEqual(names[9], "31356－第１２回－Ｎｏ．１０")
    }

    func testKadaiIsOneFile() {
        XCTAssertEqual(SubmissionNaming.buildFileNames(studentNumber: "31356", kind: .kadai(no: 3), count: 1), ["31356－Ｎｏ．３"])
        XCTAssertEqual(SubmissionNaming.maxPhotos(.kadai(no: 3)), 1)
        XCTAssertEqual(SubmissionNaming.maxPhotos(.exercise(lecture: 1)), 20)
    }

    func testStudentNumber() {
        XCTAssertTrue(SubmissionNaming.isStudentNumber("31356"))
        XCTAssertFalse(SubmissionNaming.isStudentNumber("3135"))
        XCTAssertFalse(SubmissionNaming.isStudentNumber("21B31356"))
        XCTAssertFalse(SubmissionNaming.isStudentNumber("３１３５６"))
    }
}
