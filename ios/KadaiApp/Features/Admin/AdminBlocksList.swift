import KadaiCore
import SwiftUI

struct AdminBlocksList: View {
    @EnvironmentObject private var model: AppModel
    @State private var blocks: [Int]?
    @State private var error: String?
    @State private var target: Int?

    var body: some View {
        AdminList(ready: blocks != nil, error: error, reload: load) {
            Section("再登録をブロック中のCanvas利用者ID") {
                if blocks?.isEmpty == true { Text("ブロック中の利用者はいません") }
                ForEach(blocks ?? [], id: \.self) { id in
                    HStack {
                        Text(String(id))
                        Spacer()
                        Button("解除") { target = id }
                    }
                }
            }
        }
        .confirmationDialog("再登録を許可しますか？", isPresented: Binding(
            get: { target != nil }, set: { if !$0 { target = nil } }
        ), presenting: target) { id in
            Button("ブロック解除") { Task { await unblock(id) } }
        }
    }

    private func load() async {
        guard let api = model.services.api() else { return }
        error = nil
        do { blocks = try await api.adminBlocks() }
        catch { self.error = model.message(for: error) }
    }

    private func unblock(_ id: Int) async {
        guard let api = model.services.api() else { return }
        do {
            try await api.adminUnblock(id: id)
            await load()
        } catch { self.error = model.message(for: error) }
    }
}
