import XCTest

/// デモに入った直後の、データ提供の確認と通知の案内を閉じてタブの画面まで進める。
@MainActor
func passFirstRunScreens(_ app: XCUIApplication) {
    let tab = app.tabBars.buttons["課題"]
    for _ in 0..<40 {
        if tab.exists && tab.isHittable { return }
        let decline = app.buttons["提供しない"]
        let later = app.buttons["あとで"]
        if decline.exists && decline.isHittable {
            decline.tap()
        } else if later.exists && later.isHittable {
            later.tap()
        } else if app.staticTexts["データの取り扱い"].exists || decline.exists {
            app.swipeUp()
        }
        Thread.sleep(forTimeInterval: 0.5)
    }
}
