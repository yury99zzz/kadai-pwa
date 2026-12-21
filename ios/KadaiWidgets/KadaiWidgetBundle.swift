import WidgetKit
import SwiftUI

@main
struct KadaiWidgetBundle: WidgetBundle {
    var body: some Widget {
        // ホーム画面のウィジェット（KadaiPrototypeWidget）は、中身が試作データなので出さない。
        // 本物のデータにつないだら戻す（docs/ios_design.md Step I-8）
        DeadlineLiveActivityWidget()
    }
}
