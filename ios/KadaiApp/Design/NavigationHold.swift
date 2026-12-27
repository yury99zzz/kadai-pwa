import SwiftUI

/// 受験や入力の画面が開いている間は、通知や kadai:// による画面の切り替えを待たせる
/// （切り替えると下の画面ごと差し替わり、開いている画面が閉じて入力が消える）。閉じた後に RootView が開く。
private struct NavigationHoldModifier: ViewModifier {
    @State private var id = UUID()

    func body(content: Content) -> some View {
        content
            .onAppear { AppModel.shared.navigationHolds.insert(id) }
            .onDisappear { AppModel.shared.navigationHolds.remove(id) }
    }
}

extension View {
    func holdsNavigation() -> some View { modifier(NavigationHoldModifier()) }
}
