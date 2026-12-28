import KadaiCore
import SwiftUI

/// 端末に保存した資料の整理（アプリだけの設定）。
struct StorageSettingsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var confirmClearPinned = false
    @State private var cachedCount = 0
    @State private var cachedBytes: Int64 = 0
    @State private var cacheNotice: String?

    var body: some View {
        List {
            Section {
                Text("教科書は「授業」から取り込み、長押しで差し替え・削除できます。端末だけに保存され、下のキャッシュ消去では消えません。ログアウト時は削除されます。")
            }
            .kadaiRow()

            Section {
                LabeledContent("保存済みファイル", value: cachedCount == 0 ? "なし" : "\(cachedCount)件（\(TextbookAnswerHelper.formatByteSize(cachedBytes))）")
                Button("一時キャッシュを消去") {
                    MaterialDownloader.cancelAll()
                    try? model.services.materialCache.clearAll(keepPinned: true)
                    refresh()
                    cacheNotice = "ピン留め以外のキャッシュを消去しました"
                }
                .disabled(cachedCount == 0)

                if cachedCount > 0 {
                    Button("保存済みファイルをすべて消去", role: .destructive) {
                        confirmClearPinned = true
                    }
                }
                if let cacheNotice {
                    Text(cacheNotice)
                        .font(.footnote)
                        .foregroundStyle(Theme.muted)
                }
            } footer: {
                Text("ピン留めしたファイルは、一時キャッシュを消去しても残ります。ピン留めしていないファイルは、端末の空きが少なくなると自動で消えることがあります。")
            }
            .kadaiRow()
        }
        .kadaiList()
        .navigationTitle("端末に保存したファイル")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear { refresh() }
        .confirmationDialog("保存済みファイルをすべて消去しますか？", isPresented: $confirmClearPinned, titleVisibility: .visible) {
            Button("すべて消去", role: .destructive) {
                MaterialDownloader.cancelAll()
                try? model.services.materialCache.clearAll(keepPinned: false)
                refresh()
                cacheNotice = "保存済みファイルをすべて消去しました"
            }
        } message: {
            Text("ピン留めした授業資料も端末から削除されます（再度開くと再ダウンロードできます）。")
        }
    }

    private func refresh() {
        let entries = model.services.materialCache.allEntries()
        cachedCount = entries.count
        cachedBytes = entries.reduce(0) { $0 + $1.byteSize }
    }
}
