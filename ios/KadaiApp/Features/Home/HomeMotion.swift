import SwiftUI
import KadaiCore

enum HomeMotion {
    static func spring(_ duration: Double) -> Animation {
        .timingCurve(0.2, 0.9, 0.25, 1.12, duration: duration)
    }
}

/// 保存は待たせず、行が抜けるまで表示だけを操作前の状態に保つ。
struct CompletingRow {
    let item: LocalAssignment
    let token = UUID()
    var checked = false
    var bounced = false
    var struck = false
    var leaving = false
}

struct CompletionCircle: View {
    let progress: CompletingRow?

    var body: some View {
        Circle()
            .fill(Theme.accent.opacity(progress == nil ? 0 : 1))
            .overlay { Circle().strokeBorder(Theme.accent, lineWidth: 1.5) }
            .overlay {
                Image(systemName: "checkmark")
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(Theme.bg)
                    .opacity(progress?.checked == true ? 1 : 0)
                    .accessibilityHidden(true)
            }
            .frame(width: 28, height: 28)
            .scaleEffect(progress?.bounced == false ? 1.35 : 1)
    }
}

extension View {
    func completionExit(_ leaving: Bool) -> some View {
        visualEffect { view, proxy in
            view.offset(x: leaving ? proxy.size.width * 1.1 : 0)
        }
        .opacity(leaving ? 0 : 1)
    }
}

/// スクロール中は一覧を再描画せず、押された時だけ位置を読む。
final class HomeTitleFrames {
    var origins: [String: CGPoint] = [:]
}
