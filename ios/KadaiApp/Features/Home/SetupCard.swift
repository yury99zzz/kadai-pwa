import KadaiCore
import SwiftUI

/// 登録した直後の人に、ホームで出す「はじめの設定」。全部終わるか、閉じるまで出す。
struct SetupCard: View {
    static let key = "home.setup"

    @EnvironmentObject private var model: AppModel
    @AppStorage(SetupCard.key) private var isActive = false
    /// 連携が使えないサーバーでは出さない
    @State private var link: CanvasLinkInfo?

    private struct Step: Identifiable {
        let id: Int
        let title: String
        let note: String
        let done: Bool
        let open: () -> Void
    }

    private var steps: [Step] {
        var out = [
            Step(id: 0, title: "受けているコースを選ぶ", note: "選んだコースの課題だけが出ます", done: (model.me?.courseCount ?? 0) > 0) {
                model.route(.courses)
            },
            Step(id: 1, title: "通知を許可する", note: "締切の前にこの端末へ知らせます", done: model.notificationsAllowed == true) {
                model.route(.settings(paired: false))
            },
        ]
        if link?.available == true {
            out.append(Step(id: 2, title: "Canvas と連携する", note: "出した課題が自動で消えます（あとからでもできます）", done: link?.linked == true) {
                model.openMenuDestination = .canvas
                model.route(.menu)
            })
        }
        return out
    }

    var body: some View {
        let all = steps
        let next = all.first { !$0.done }?.id
        VStack(alignment: .leading, spacing: 10) {
            Text("はじめの設定（\(all.filter(\.done).count)/\(all.count)）").font(.body.weight(.bold))
            ForEach(Array(all.enumerated()), id: \.element.id) { i, step in
                Button(action: step.open) {
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Group {
                            if step.done { Image(systemName: "checkmark") } else { Text("\(i + 1)") }
                        }
                        .font(.footnote.weight(.bold))
                        .foregroundStyle(step.id == next ? Theme.accent : Theme.muted)
                        .frame(width: 18)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(step.title)
                                .font(.subheadline.weight(step.id == next ? .semibold : .regular))
                                .foregroundStyle(step.done ? Theme.muted : Color.primary)
                            Text(step.done ? "済み" : step.note).font(.footnote).foregroundStyle(Theme.muted)
                        }
                        .multilineTextAlignment(.leading)
                        Spacer(minLength: 0)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            Button("閉じる") { isActive = false }
                .buttonStyle(.kadaiSecondary)
                .controlSize(.small)
        }
        .padding(.vertical, 8)
        .task {
            link = try? await model.services.api()?.fetchCanvasLinkInfo()
            // 連携の状態が取れなかった時は、終わったと決めつけない
            if link != nil, steps.allSatisfy(\.done) { isActive = false }
        }
    }
}
