import WidgetKit
import SwiftUI

@main
struct KadaiWidgetBundle: WidgetBundle {
    var body: some Widget {
        KadaiPrototypeWidget()
        DeadlineLiveActivityWidget()
    }
}
