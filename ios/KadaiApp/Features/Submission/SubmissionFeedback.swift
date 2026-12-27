import SwiftUI

/// 提出の結果を、触覚と読み上げでも知らせる（結果は画面の下のほうに出るので、気づきにくいため）
struct SubmissionFeedback: ViewModifier {
    /// 提出・予約ができるたびに増やす
    let success: Int
    let failure: String?
    let notice: String?

    func body(content: Content) -> some View {
        content
            .sensoryFeedback(.success, trigger: success)
            .sensoryFeedback(trigger: failure) { _, new -> SensoryFeedback? in
                new == nil ? nil : .error
            }
            .onChange(of: failure) { _, new in announce(new) }
            .onChange(of: notice) { _, new in announce(new) }
    }

    private func announce(_ text: String?) {
        if let text { AccessibilityNotification.Announcement(text).post() }
    }
}
