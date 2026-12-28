import XCTest

final class DemoFlowTests: XCTestCase {
    private enum Failure: Error {
        case unavailable(String)
    }

    @MainActor
    func testAssignmentsTab() throws {
        let app = try enter("01")
        try stage("demo-01-assignments", "課題一覧") {
            try ready(assignment(app))
        }
    }

    @MainActor
    func testCalendarTab() throws {
        let app = try enter("02")
        try stage("demo-02-calendar", "カレンダー") {
            try tap(app.tabBars.buttons["カレンダー"])
            try ready(timetableButton(app))
        }
        try stage("demo-02-timetable", "時間割の表示") {
            try tap(timetableButton(app))
            try ready(app.buttons["日付の週に戻る"])
        }
    }

    @MainActor
    func testMaterialsTab() throws {
        let app = try enter("03")
        try stage("demo-03-materials", "授業一覧に受講科目が表示される") {
            try tap(app.tabBars.buttons["授業"])
            let course = app.descendants(matching: .any).matching(
                NSPredicate(format: "label CONTAINS %@", "構造力学及び演習Ⅱ")
            ).firstMatch
            try ready(course)
        }
    }

    @MainActor
    func testMenuTab() throws {
        let app = try enter("04")
        try openMenu(app, "04")
    }

    @MainActor
    func testAssignmentDetailAndBack() throws {
        let app = try enter("05")
        try openDetail(app, "05")
        try stage("demo-05-back", "詳細から課題一覧に戻る") {
            let back = app.navigationBars.buttons.element(boundBy: 0)
            try ready(back)
            guard back.label != "その他の操作" else { throw Failure.unavailable("戻る") }
            back.tap()
            try ready(assignment(app))
        }
    }

    @MainActor
    func testCompleteAssignment() throws {
        let app = try enter("06")
        try openDetail(app, "06")
        try stage("demo-06-completed", "課題に提出済みの印を付ける") {
            let mark = app.buttons["提出済みにする"]
            for _ in 0..<4 {
                if mark.exists && mark.isHittable { break }
                app.swipeUp()
            }
            try tap(mark)
            try ready(app.buttons["未提出に戻す"])
        }
    }

    @MainActor
    func testLessonPDF() throws {
        let app = try enter("07")
        try openMaterials(app, "07")
        try stage("demo-07-lesson", "講義資料の全3ページを読み込む") {
            try tap(app.buttons["最新の資料 第13回 講義資料.pdf"])
            try ready(button(app, containing: "、全3ページ）"))
        }
    }

    @MainActor
    func testTextbookPDF() throws {
        let app = try enter("08")
        try openMaterials(app, "08")
        try stage("demo-08-textbook", "教科書の全40ページを読み込む") {
            try tap(button(app, containing: "橋のある町（見本）.pdf"))
            try ready(button(app, containing: "、全40ページ）"))
        }
    }

    @MainActor
    func testNotices() throws {
        let app = try enter("09")
        try openMenu(app, "09")
        try stage("demo-09-notices", "大学からのお知らせ一覧") {
            try tap(button(app, containing: "大学からのお知らせ"))
            try ready(button(app, containing: "冬季休業中の事務室の窓口について"))
        }
    }

    @MainActor
    func testNotificationSettings() throws {
        let app = try enter("10")
        try openMenu(app, "10")
        try stage("demo-10-settings", "通知設定") {
            try tap(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "通知")).firstMatch)
            try ready(app.staticTexts["この端末の通知"])
        }
    }

    @MainActor
    func testExitDemo() throws {
        let app = try enter("11")
        try stage("demo-11-login", "デモを終了してログイン画面に戻る") {
            try tap(app.buttons["デモを終了"])
            try ready(app.buttons["アカウントなしで試す（デモ）"])
            XCTAssertFalse(app.buttons["デモを終了"].exists)
        }
    }
}

@MainActor
private extension DemoFlowTests {
    func stage(_ name: String, _ title: String, _ body: () throws -> Void) throws {
        try XCTContext.runActivity(named: title) { activity in
            // 待機が時間切れになった場合も、その時点の画面を残す。
            defer {
                let png = XCUIScreen.main.screenshot().pngRepresentation
                let shot = XCTAttachment(data: png, uniformTypeIdentifier: "public.png")
                shot.name = name
                shot.lifetime = .keepAlways
                activity.add(shot)
            }
            try body()
        }
    }

    func ready(_ element: XCUIElement) throws {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        for _ in 0..<20 {
            let alert = springboard.alerts.firstMatch
            if alert.exists {
                for label in ["許可しない", "あとで", "Don’t Allow", "Don't Allow", "Not Now", "OK"] {
                    let choice = alert.buttons[label]
                    if choice.exists {
                        choice.tap()
                        break
                    }
                }
            } else if element.waitForExistence(timeout: 1), element.isHittable {
                return
            }
            Thread.sleep(forTimeInterval: 0.2)
        }
        throw Failure.unavailable(element.description)
    }

    func tap(_ element: XCUIElement) throws {
        try ready(element)
        element.tap()
    }

    func button(_ app: XCUIApplication, containing text: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label CONTAINS %@", text)).firstMatch
    }

    func assignment(_ app: XCUIApplication) -> XCUIElement {
        app.buttons.matching(NSPredicate(
            format: "label CONTAINS %@ AND NOT (label CONTAINS %@)",
            "第13回 授業内演習", "提出済みにする"
        )).firstMatch
    }

    func enter(_ number: String) throws -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-AppleLanguages", "(ja)", "-AppleLocale", "ja_JP",
                               "-appearance", "dark"]
        try stage("demo-\(number)-start", "ログイン画面からデモに入る") {
            app.launch()
            try tap(app.buttons["アカウントなしで試す（デモ）"])
            passFirstRunScreens(app)
            try tap(app.tabBars.buttons["課題"])
            try ready(app.buttons["デモを終了"])
            try ready(app.tabBars.buttons["課題"])
        }
        return app
    }

    func openDetail(_ app: XCUIApplication, _ number: String) throws {
        try stage("demo-\(number)-detail", "第13回 授業内演習の詳細") {
            try tap(assignment(app))
            try ready(app.buttons["その他の操作"])
        }
    }

    func openMaterials(_ app: XCUIApplication, _ number: String) throws {
        try stage("demo-\(number)-materials", "授業一覧") {
            try tap(app.tabBars.buttons["授業"])
            try ready(app.staticTexts["今のQの授業"])
        }
    }

    func openMenu(_ app: XCUIApplication, _ number: String) throws {
        try stage("demo-\(number)-menu", "メニューの設定項目") {
            try tap(app.tabBars.buttons["メニュー"])
            try ready(app.buttons.matching(NSPredicate(
                format: "label BEGINSWITH %@ AND NOT (label BEGINSWITH %@)", "アカウント", "アカウントなしで"
            )).firstMatch)
        }
    }
}
