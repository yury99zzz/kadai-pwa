import KadaiCore
import SwiftUI

struct QuizBetaNotice: View {
    var body: some View {
        Text("アプリの小テスト機能はβ版です。試験運用中のため、提出後は Canvas でも提出状況を確認してください。")
            .font(.footnote)
            .foregroundStyle(Theme.muted)
    }
}

/// 課題の詳細の「小テスト」欄：受験前の条件と、アプリで受けるボタン。条件は読み取りだけで、受験は始めない。
struct QuizCard: View {
    let quizKind: String
    let unpublished: Bool
    let info: QuizInfo?
    let submission: MySubmission?
    let failed: Bool
    let fixed: Bool
    let refresh: () -> Void
    let open: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("小テスト（\(quizKind == "new" ? "New Quizzes" : "クラシッククイズ")）").font(.headline)
            QuizBetaNotice()
            if unpublished {
                Text("まだ公開されていません。公開時に条件を再確認します。")
                    .font(.subheadline).foregroundStyle(Theme.muted)
            }
            if info == nil && !failed {
                Text("条件を確認中…").font(.subheadline).foregroundStyle(Theme.muted)
            }
            if failed {
                Text("条件を読み込めませんでした。受ける前に、Canvasの画面で回数と制限時間を確認してください。")
                    .font(.subheadline)
                    .foregroundStyle(Theme.muted)
                Button(unpublished ? "もう一度確認" : "もう一度", action: refresh).buttonStyle(.kadaiSecondary).controlSize(.small)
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
                let score = submission?.available == true && submission?.graded == true ? submission?.score : nil
                if let score {
                    let total = info.pointsPossible.map { " / \(QuizScore.text($0))" } ?? ""
                    Text("\(QuizScore.text(score))\(total) 点")
                        .font(.largeTitle.bold()).monospacedDigit().frame(maxWidth: .infinity)
                }
                if fixed {
                    Text("点数は確定しています").font(.subheadline)
                    Button("最新を確認", action: refresh).buttonStyle(.kadaiSecondary).controlSize(.small)
                } else if unpublished || info.reason == "locked" {
                    Button("もう一度確認", action: refresh).buttonStyle(.kadaiSecondary).controlSize(.small)
                } else if QuizDetailCache.isClosed(info, now: Date()) {
                    Button("最新を確認", action: refresh).buttonStyle(.kadaiSecondary).controlSize(.small)
                } else if info.inApp == true, score != nil {
                    Button("もう一度受ける", action: open).buttonStyle(.kadaiSecondary).controlSize(.small)
                } else if info.inApp == true {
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
