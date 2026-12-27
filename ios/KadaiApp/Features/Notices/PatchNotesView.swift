import KadaiCore
import SwiftUI

/// パッチノート。新しい順。通知のリンクで来たパッチは開いて、そこまで移動する
struct PatchNotesView: View {
    var target: String?

    @EnvironmentObject private var model: AppModel
    @State private var notes: [PatchNote]?
    @State private var openIds: Set<String> = []
    @State private var errorText: String?

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    Text("アプリの更新内容です。新しい順に表示しています。").font(.footnote).foregroundStyle(Theme.muted)
                    if let errorText {
                        LoadErrorView(message: errorText) { Task { await load(proxy) } }
                    }
                    if let notes {
                        ForEach(notes) { n in card(n).id(n.id) }
                    } else if errorText == nil {
                        LoadingView()
                    }
                }
                .padding(16)
            }
            .background(Theme.bg)
            .task(id: target) { await load(proxy) }
        }
        .navigationTitle("パッチノート")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func card(_ n: PatchNote) -> some View {
        DisclosureGroup(isExpanded: Binding(
            get: { openIds.contains(n.id) },
            set: { if $0 { openIds.insert(n.id) } else { openIds.remove(n.id) } }
        )) {
            VStack(alignment: .leading, spacing: 6) {
                Text(n.summary)
                ForEach(Array(n.items.enumerated()), id: \.offset) { _, item in
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text("・")
                        Text(item)
                    }
                }
            }
            .font(.subheadline)
            .foregroundStyle(Color.primary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, 8)
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text(n.title).font(.subheadline.weight(.bold)).foregroundStyle(Color.primary)
                Text(n.dateText).font(.footnote).monospacedDigit().foregroundStyle(Theme.muted)
            }
            .multilineTextAlignment(.leading)
        }
        .fullCard()
    }

    private func load(_ proxy: ScrollViewProxy) async {
        // 端末に残っている分を先に出す（圏外でも読める）
        if notes == nil, let saved = try? model.services.db.patchNotes(), !saved.isEmpty {
            notes = saved
            await reveal(saved, proxy)
        }
        guard let api = model.services.api() else { return }
        do {
            let fresh = try await api.fetchPatchNotes()
            notes = fresh
            errorText = nil
            await reveal(fresh, proxy)
        } catch {
            if Task.isCancelled { return }
            let text = model.message(for: error)
            if notes != nil, let at = model.lastSyncedAt {
                errorText = "\(text)（\(Freshness.asOf(at, now: Date()))を表示しています）"
            } else {
                errorText = text
            }
        }
    }

    /// 通知で指された版（なければ最新）を開く
    private func reveal(_ list: [PatchNote], _ proxy: ScrollViewProxy) async {
        if let target, list.contains(where: { $0.id == target }) {
            openIds.insert(target)
            try? await Task.sleep(for: .milliseconds(200))
            proxy.scrollTo(target, anchor: .top)
        } else if let first = list.first {
            openIds.insert(first.id)
        }
    }
}
