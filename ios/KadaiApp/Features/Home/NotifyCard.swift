import SwiftUI

/// 通知が許可されていない時に、課題の一覧の上で出す案内。その場で許可できる。
/// 閉じたら 3 日は出さない（毎回出すとじゃま、二度と出さないと届いていないことに気づけない）。
struct NotifyCard: View {
    @EnvironmentObject private var model: AppModel
    @AppStorage("home.notifyCardHiddenAt") private var hiddenAt = 0.0
    @State private var busy = false
    @Environment(\.dynamicTypeSize) private var typeSize

    static func isHidden(hiddenAt: Double, now: Date) -> Bool {
        let passed = now.timeIntervalSince1970 - hiddenAt
        return hiddenAt > 0 && passed >= 0 && passed < 3 * 86_400
    }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: "bell")
                .font(.system(size: 19))
                .foregroundStyle(Theme.accent)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 8) {
                Text("通知がオフです").font(.body.weight(.semibold))
                Text("締切の前のお知らせが、この iPhone に届きません。")
                    .font(.subheadline)
                    .foregroundStyle(Theme.muted)
                let buttons = typeSize.isAccessibilitySize
                    ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 8))
                buttons {
                    Button(busy ? "設定中…" : "通知を許可する") {
                        busy = true
                        Task {
                            await model.allowNotifications()
                            busy = false
                        }
                    }
                    .buttonStyle(.kadaiPrimary)
                    .disabled(busy)
                    Button("あとで") { hiddenAt = Date().timeIntervalSince1970 }
                        .buttonStyle(.kadaiSecondary)
                        .disabled(busy)
                }
            }
        }
        .padding(.vertical, 8)
    }
}
