import SwiftUI

/// 通知が許可されていない時に、未提出の一覧の上で出す 1 行の案内。その場で許可できる。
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
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 8))
        layout {
            Label("締切の通知が届きません", systemImage: "bell.slash")
                .font(.subheadline.weight(.semibold))
                .frame(maxWidth: .infinity, alignment: .leading)
            Button(busy ? "設定中…" : "許可する") {
                busy = true
                Task {
                    await model.allowNotifications()
                    busy = false
                }
            }
            .buttonStyle(.kadaiPrimary)
            .controlSize(.small)
            .disabled(busy)
            .accessibilityLabel("通知を許可する")
            Button {
                hiddenAt = Date().timeIntervalSince1970
            } label: {
                Image(systemName: "xmark")
                    .foregroundStyle(Theme.muted)
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.borderless)
            .disabled(busy)
            .accessibilityLabel("あとで（案内を閉じる）")
        }
    }
}
