import WidgetKit
import SwiftUI

@main
struct KadaiWidgetBundle: WidgetBundle {
    var body: some Widget {
        UpcomingAssignmentsWidget()
        NextClassWidget()
        KadaiLockScreenWidget()
        DeadlineLiveActivityWidget()
    }
}
