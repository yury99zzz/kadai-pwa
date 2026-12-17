import XCTest
@testable import KadaiCore

final class HTMLTextTests: XCTestCase {
    func testParagraphsBoldAndLink() {
        let html = "<p>演習問題を<strong>解いて</strong>提出</p><p>詳細は<a href=\"https://example.com/a?x=1&amp;y=2\">こちら</a></p>"
        let blocks = HTMLText.parse(html)
        XCTAssertEqual(blocks.count, 2)
        XCTAssertEqual(blocks[0], .paragraph([
            HTMLSpan(text: "演習問題を"),
            HTMLSpan(text: "解いて", bold: true),
            HTMLSpan(text: "提出"),
        ]))
        XCTAssertEqual(blocks[1].spans.last, HTMLSpan(text: "こちら", link: "https://example.com/a?x=1&y=2"))
    }

    func testListsAndHeadings() {
        let html = "<h3>提出方法</h3><ul><li>写真を撮る</li><li>PDF にする</li></ul><ol><li>一</li><li>二</li></ol>"
        let blocks = HTMLText.parse(html)
        XCTAssertEqual(blocks.count, 5)
        XCTAssertEqual(blocks[0], .heading(level: 3, spans: [HTMLSpan(text: "提出方法")]))
        XCTAssertEqual(blocks[1], .listItem(marker: "•", spans: [HTMLSpan(text: "写真を撮る")]))
        XCTAssertEqual(blocks[3], .listItem(marker: "1.", spans: [HTMLSpan(text: "一")]))
        XCTAssertEqual(blocks[4], .listItem(marker: "2.", spans: [HTMLSpan(text: "二")]))
    }

    func testBrSplitsAndWhitespaceCollapses() {
        let blocks = HTMLText.parse("1行目<br>  2行目\n\n  続き")
        XCTAssertEqual(blocks.map { $0.spans.map(\.text).joined() }, ["1行目", "2行目 続き"])
    }

    func testEntitiesAndDroppedContent() {
        XCTAssertEqual(HTMLText.plain("<p>A &amp; B &lt;C&gt; &#12354; &#x3042; &nbsp;D</p>"), "A & B <C> あ あ D")
        XCTAssertEqual(HTMLText.plain("<p>見える</p><script>alert(1)</script><style>p{}</style><!-- 見えない --><p>これも</p>"), "見える\nこれも")
    }

    func testMalformedInputDoesNotCrash() {
        XCTAssertEqual(HTMLText.plain("<p>閉じない"), "閉じない")
        XCTAssertEqual(HTMLText.plain("a < b"), "a < b")
        XCTAssertEqual(HTMLText.plain(""), "")
        _ = HTMLText.parse("<a href=>x</a></b></i><li>x")
    }
}
