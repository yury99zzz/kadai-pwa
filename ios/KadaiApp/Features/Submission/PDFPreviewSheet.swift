import PDFKit
import SwiftUI
import KadaiCore

/// PDFKit を使ったネイティブ PDF 表示ビュー。
struct NativePDFView: UIViewRepresentable {
    let data: Data

    /// 表示中の中身。毎回 PDF を書き出して比べないために持つ
    final class Coordinator {
        var data: Data?
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> PDFView {
        let view = PDFView()
        view.autoScales = true
        view.displayMode = .singlePageContinuous
        view.displayDirection = .vertical
        view.backgroundColor = .secondarySystemBackground
        context.coordinator.data = data
        view.document = PDFDocument(data: data)
        return view
    }

    func updateUIView(_ view: PDFView, context: Context) {
        if context.coordinator.data != data {
            context.coordinator.data = data
            view.document = PDFDocument(data: data)
        }
    }
}

/// 生成済み PDF の実物プレビューシート。複数ファイル時は上部ピッカーで切り替えられる。
/// 予約提出前の必須確認シートとしても使う。
struct PDFPreviewSheet: View {
    let files: [PDFUploadFile]
    var headerTitle: String = "PDF プレビュー"
    var confirmMessage: String? = nil
    var confirmButtonTitle: String? = nil
    var onConfirm: (() -> Void)? = nil

    @State private var selectedIndex = 0
    /// ファイルごとのページ数（body のたびに PDF を解析しない）
    @State private var pageCounts: [Int: Int] = [:]
    @Environment(\.dismiss) private var dismiss

    private var currentFile: PDFUploadFile? {
        guard !files.isEmpty else { return nil }
        let idx = min(max(0, selectedIndex), files.count - 1)
        return files[idx]
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                if files.count > 1 {
                    Picker("ファイル", selection: $selectedIndex) {
                        ForEach(Array(files.enumerated()), id: \.offset) { idx, f in
                            Text("\(idx + 1)枚目").tag(idx)
                        }
                    }
                    .pickerStyle(.segmented)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
                }

                if let file = currentFile {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(file.name)
                            .font(.system(.footnote, design: .monospaced).weight(.semibold))
                            .textSelection(.enabled)
                        Text("\(Self.sizeText(file.data.count))\(pageCounts[selectedIndex].map { " · \($0) ページ" } ?? "")")
                            .font(.caption)
                            // 共有の拡張でも使うので Theme を使わない。`.secondary` より濃くする
                            .foregroundStyle(Color.primary.opacity(0.7))
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
                    .background(Color(.secondarySystemGroupedBackground))

                    NativePDFView(data: file.data)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ContentUnavailableView("PDF がありません", systemImage: "doc")
                }

                if let confirmMessage, let confirmButtonTitle, let onConfirm {
                    VStack(spacing: 10) {
                        Text(confirmMessage)
                            .font(.subheadline)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Button {
                            dismiss()
                            onConfirm()
                        } label: {
                            // 共有の拡張でも使うので、アプリの色の定義は使わずに白黒にする
                            Text(confirmButtonTitle).frame(maxWidth: .infinity).foregroundStyle(Color(.systemBackground))
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(Color.primary)
                        .controlSize(.large)
                    }
                    .padding(16)
                    .background(.regularMaterial)
                }
            }
            .task(id: selectedIndex) {
                if pageCounts[selectedIndex] == nil, let file = currentFile {
                    pageCounts[selectedIndex] = Self.pageCount(file.data)
                }
            }
            .navigationTitle(headerTitle)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("閉じる") { dismiss() }
                }
            }
        }
    }

    private static func pageCount(_ data: Data) -> Int {
        PDFDocument(data: data)?.pageCount ?? 0
    }

    private static func sizeText(_ bytes: Int) -> String {
        if bytes < 1024 { return "\(bytes) B" }
        if bytes < 1024 * 1024 { return String(format: "%.1f KB", Double(bytes) / 1024) }
        return String(format: "%.2f MB", Double(bytes) / (1024 * 1024))
    }
}
