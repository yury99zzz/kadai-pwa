import XCTest

final class KadaiScreenshotTests: XCTestCase {
    @MainActor
    func testDemoScreenshots() {
        continueAfterFailure = false
        let app = XCUIApplication()
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        app.launchArguments = [
            "-AppleLanguages", "(ja)", "-AppleLocale", "ja_JP",
            "-appearance", "light", "-home.tab", "assignments"
        ]
        app.launch()

        func dismissPermission() {
            let alert = springboard.alerts.firstMatch
            guard alert.exists else { return }
            for label in ["許可しない", "あとで", "Don’t Allow", "Don't Allow", "Not Now", "OK", "許可", "Allow"] {
                let button = alert.buttons[label]
                if button.exists {
                    button.tap()
                    return
                }
            }
        }

        func ready(_ element: XCUIElement) {
            for _ in 0..<20 {
                dismissPermission()
                if element.waitForExistence(timeout: 1), element.isHittable { return }
                Thread.sleep(forTimeInterval: 0.2)
            }
            print("UITREE-BEGIN\n\(app.debugDescription)\nUITREE-END")
            XCTFail("操作できる状態になりませんでした \(element)")
        }

        func capture(_ name: String) {
            // タブやタイトルの移動が終わってから画面全体を保存する。
            dismissPermission()
            Thread.sleep(forTimeInterval: 1)
            XCTAssertFalse(springboard.alerts.firstMatch.exists)
            let png = XCUIScreen.main.screenshot().pngRepresentation
            let shot = XCTAttachment(data: png, uniformTypeIdentifier: "public.png")
            shot.name = name
            shot.lifetime = .keepAlways
            add(shot)
        }

        let demo = app.buttons["アカウントなしで試す（デモ）"]
        ready(demo)
        demo.tap()
        passFirstRunScreens(app)

        // 右端の提出済みボタンにも同じ課題名が入る。
        let row = app.buttons.matching(NSPredicate(
            format: "label CONTAINS %@ AND NOT (label CONTAINS %@)",
            "第13回 授業内演習", "提出済みにする"
        )).firstMatch
        ready(row)
        capture("01-assignments")
        row.tap()
        ready(app.buttons["その他の操作"])
        capture("02-assignment-detail")

        let back = app.navigationBars.buttons.element(boundBy: 0)
        ready(back)
        XCTAssertNotEqual(back.label, "その他の操作")
        back.tap()
        ready(row)
        let calendar = app.tabBars.buttons["カレンダー"]
        ready(calendar)
        calendar.tap()
        let timetable = timetableButton(app)
        ready(timetable)
        capture("03-calendar")
        timetable.tap()
        ready(app.buttons["日付の週に戻る"])
        ready(app.buttons["日付の週に戻る"])
        capture("04-timetable")
    }
}
