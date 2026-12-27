import KadaiCore
import SwiftUI

/// 課題の詳細の「小テスト」欄：受験前の条件と、アプリで受けるボタン。条件は読み取りだけで、受験は始めない。
struct QuizCard: View {
    let assignmentId: String
    let quizKind: String
    /// アプリで受けられるかを呼び元に伝える（分かるまでは nil。読めなければ false）
    @Binding var inApp: Bool?
    let open: () -> Void
    @EnvironmentObject private var model: AppModel
    @State private var info: QuizInfo?
    @State private var failed = false
    @State private var attempt = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("小テスト（\(quizKind == "new" ? "New Quizzes" : "クラシッククイズ")）").font(.headline)
            if info == nil && !failed {
                Text("条件を確認中…").font(.subheadline).foregroundStyle(Theme.muted)
            }
            if failed {
                Text("条件を読み込めませんでした。受ける前に、Canvasの画面で回数と制限時間を確認してください。")
                    .font(.subheadline)
                    .foregroundStyle(Theme.muted)
                Button("もう一度") { attempt += 1 }.buttonStyle(.kadaiSecondary).controlSize(.small)
            }
            if let info {
                if info.available {
                    QuizConditions(info: info)
                    if info.reason == "locked" {
                        Text("いまは受けられない時期（または期間外）の可能性があります。")
                            .font(.footnote.weight(.semibold))
                    }
                } else {
                    Text(info.unavailableText).font(.subheadline).foregroundStyle(Theme.muted)
                }
                if info.inApp == true {
                    Button(action: open) {
                        Label("アプリで受ける", systemImage: "pencil.and.list.clipboard").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.kadaiPrimary)
                    .controlSize(.large)
                } else if let reason = info.inAppReason {
                    Text(reason).font(.footnote).foregroundStyle(Theme.muted)
                }
            }
        }
        .fullCard()
        .task(id: "\(assignmentId)|\(attempt)") {
            guard let api = model.services.api() else { return }
            failed = false
            do {
                info = try await api.fetchQuizInfo(assignmentId: assignmentId)
                inApp = info?.inApp == true
                #if DEBUG
                if DemoMode.isOn, UserDefaults.standard.string(forKey: "kadai-quiz") != nil, info?.inApp == true { open() }
                #endif
            } catch {
                if !Task.isCancelled {
                    failed = true
                    inApp = false
                }
            }
        }
    }
}

/// 受ける前の条件と注意
struct QuizConditions: View {
    let info: QuizInfo

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(info.rows, id: \.label) { row in
                HStack(alignment: .firstTextBaseline) {
                    Text(row.label).font(.footnote).foregroundStyle(Theme.muted).frame(width: 84, alignment: .leading)
                    Text(row.value).font(.subheadline)
                }
            }
            ForEach(info.warnings, id: \.text) { warning in
                Text(warning.text)
                    .font(.footnote.weight(warning.level == .warn ? .semibold : .regular))
                    .foregroundStyle(warning.level == .info ? Theme.muted : warning.level == .warn ? Color.primary : Theme.dangerRed)
            }
        }
    }
}
