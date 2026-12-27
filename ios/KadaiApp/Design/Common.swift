import SwiftUI

/// 読み込みの失敗と「もう一度」
struct LoadErrorView: View {
    let message: String
    let retry: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(message, systemImage: "exclamationmark.triangle")
                .font(.footnote.weight(.semibold))
                .foregroundStyle(Color.primary)
            Button("もう一度", action: retry)
                .buttonStyle(.kadaiSecondary)
                .controlSize(.small)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct LoadingView: View {
    var body: some View {
        ProgressView("読み込み中…")
            .frame(maxWidth: .infinity)
            .padding(.vertical, 24)
    }
}

/// カードの中の小さな区切りの見出し
struct SectionLabel: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text)
            .font(.footnote.weight(.bold))
            .foregroundStyle(Theme.muted)
            .padding(.top, 12)
    }
}

extension View {
    /// 画面の横幅いっぱいのカード
    func fullCard() -> some View {
        frame(maxWidth: .infinity, alignment: .leading).card()
    }
}
