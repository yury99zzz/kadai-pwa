import KadaiCore
import SwiftUI

/// 端末に保存した資料の整理（アプリだけの設定）。
struct StorageSettingsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var confirmClearPinned = false
    @State private var cachedCount = 0
    @State private var cachedBytes: Int64 = 0
    @State private var cacheNotice: String?
    @AppStorage(TextbookPrefetcher.key) private var autoSave = true

    var body: some View {
        List {
            Section {
                Toggle("Wi-Fiで教科書を自動保存", isOn: $autoSave).disabled(!model.canViewTextbooks)
            } footer: {
                Text("Wi-Fiにつながっている時に、教科書を裏で保存します（数百MBになることがあります）。")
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
        .onChange(of: autoSave) { _, on in
            if on { TextbookPrefetcher.shared.start(model: model) } else { TextbookPrefetcher.shared.stop() }
        }
        .confirmationDialog("保存済みファイルをすべて消去しますか？", isPresented: $confirmClearPinned, titleVisibility: .visible) {
            Button("すべて消去", role: .destructive) {
                MaterialDownloader.cancelAll()
                try? model.services.materialCache.clearAll(keepPinned: false)
                refresh()
                cacheNotice = "保存済みファイルをすべて消去しました"
            }
        } message: {
            Text("ピン留めした教科書や解答も端末から削除されます（再度開くと再ダウンロードできます）。")
        }
    }

    private func refresh() {
        let entries = model.services.materialCache.allEntries()
        cachedCount = entries.count
        cachedBytes = entries.reduce(0) { $0 + $1.byteSize }
    }
}
