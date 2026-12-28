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

/// カレンダー右上の時間割ボタン。ツールバーでは画面の文字「時間割」で認識されることがある。
@MainActor
func timetableButton(_ app: XCUIApplication) -> XCUIElement {
    app.navigationBars.buttons.matching(
        NSPredicate(format: "label == %@ OR label == %@", "時間割", "クォーターごとの時間割")
    ).firstMatch
}
