import PDFKit
import SwiftUI
import UIKit

/// 必要な所だけを Range 要求で取りながら PDF を読む。数百MBの教科書を、全部の保存を待たずに開くため。
final class RemotePDF: @unchecked Sendable {
    private let queue = DispatchQueue(label: "kadai.remote-pdf", qos: .userInitiated)
    private let source: Source
    private var document: CGPDFDocument? // queue の上だけで触る

    init(request: URLRequest, size: Int) {
        source = Source(request: request, size: size)
    }

    /// ページ数。開けなければ 0
    func pageCount() async -> Int {
        await withCheckedContinuation { done in
            queue.async {
                if self.document == nil { self.document = self.source.makeDocument() }
                done.resume(returning: self.document?.numberOfPages ?? 0)
            }
        }
    }

    /// 1ページだけを抜き出した PDF（拡大しても荒れないよう、画像にはしない）
    func pageData(_ number: Int) async -> Data? {
        await withCheckedContinuation { done in
            queue.async {
                guard let page = self.document?.page(at: number) else { return done.resume(returning: nil) }
                let box = page.getBoxRect(.cropBox)
                let turned = page.rotationAngle % 180 != 0
                let bounds = CGRect(origin: .zero, size: turned ? CGSize(width: box.height, height: box.width) : box.size)
                self.source.failed = false
                let data = UIGraphicsPDFRenderer(bounds: bounds).pdfData { context in
                    context.beginPage()
                    let c = context.cgContext
                    c.translateBy(x: 0, y: bounds.height)
                    c.scaleBy(x: 1, y: -1)
                    c.concatenate(page.getDrawingTransform(.cropBox, rect: bounds, rotate: 0, preserveAspectRatio: true))
                    c.drawPDFPage(page)
                }
                // 通信が切れたまま描くと欠けたページになるので、出さない
                done.resume(returning: self.source.failed ? nil : data)
            }
        }
    }

    /// PDF を読む側（CGDataProvider）に、求められた位置のバイトを渡す
    private final class Source: @unchecked Sendable {
        private static let chunk = 256 * 1024
        private static let keep = 96

        private let request: URLRequest
        private let size: Int
        private let session: URLSession
        private var blocks: [Int: Data] = [:]
        private var order: [Int] = []
        var failed = false

        init(request: URLRequest, size: Int) {
            self.request = request
            self.size = size
            let config = URLSessionConfiguration.ephemeral
            #if DEBUG
            if DemoMode.isOn { config.protocolClasses = [DemoServer.self] }
            #endif
            session = URLSession(configuration: config)
        }

        deinit { session.invalidateAndCancel() }

        func makeDocument() -> CGPDFDocument? {
            var callbacks = CGDataProviderDirectCallbacks(
                version: 0, getBytePointer: nil, releaseBytePointer: nil,
                getBytesAtPosition: { info, buffer, position, count in
                    guard let info else { return 0 }
                    return Unmanaged<Source>.fromOpaque(info).takeUnretainedValue().read(buffer, at: Int(position), count: count)
                },
                releaseInfo: { info in
                    if let info { Unmanaged<Source>.fromOpaque(info).release() }
                }
            )
            let info = Unmanaged.passRetained(self).toOpaque()
            guard let provider = CGDataProvider(directInfo: info, size: off_t(size), callbacks: &callbacks) else {
                Unmanaged<Source>.fromOpaque(info).release()
                return nil
            }
            return CGPDFDocument(provider)
        }

        private func read(_ buffer: UnsafeMutableRawPointer, at position: Int, count: Int) -> Int {
            var done = 0
            while done < count, position + done < size {
                let offset = position + done
                guard let data = block(offset / Self.chunk) else {
                    failed = true
                    break
                }
                let start = offset % Self.chunk
                let length = min(count - done, data.count - start)
                if length <= 0 { break }
                data.withUnsafeBytes { raw in
                    (buffer + done).copyMemory(from: raw.baseAddress! + start, byteCount: length)
                }
                done += length
            }
            return done
        }

        private func block(_ index: Int) -> Data? {
            if let data = blocks[index] { return data }
            let first = index * Self.chunk
            let last = min(size, first + Self.chunk) - 1
            var req = request
            req.timeoutInterval = 30
            req.setValue("bytes=\(first)-\(last)", forHTTPHeaderField: "Range")
            let box = ResultBox()
            let wait = DispatchSemaphore(value: 0)
            session.dataTask(with: req) { data, response, _ in
                // 206 以外は、ファイル全体やエラーの本文なので使わない
                if (response as? HTTPURLResponse)?.statusCode == 206 { box.data = data }
                wait.signal()
            }.resume()
            wait.wait()
            guard let data = box.data else { return nil }
            blocks[index] = data
            order.append(index)
            if order.count > Self.keep { blocks[order.removeFirst()] = nil }
            return data
        }

        private final class ResultBox: @unchecked Sendable {
            var data: Data?
        }
    }
}

/// 保存が終わる前の教科書を読む画面（1ページずつ）。
struct StreamingPDFView: View {
    let request: URLRequest
    let size: Int
    @Binding var page: Int

    @State private var pdf: RemotePDF?
    @State private var total = 0
    @State private var data: Data?
    @State private var failed = false
    @State private var attempt = 0
    @State private var askingPage = false
    @State private var input = ""

    var body: some View {
        VStack(spacing: 0) {
            ZStack {
                if let data {
                    SinglePageView(data: data)
                }
                if failed {
                    VStack(spacing: 12) {
                        Text("ページを読み込めませんでした。電波の状態を確認してください。")
                            .multilineTextAlignment(.center)
                        Button("やり直す") {
                            pdf = nil
                            total = 0
                            attempt += 1
                        }
                        .buttonStyle(.kadaiPrimary)
                    }
                    .padding(24)
                } else if data == nil {
                    ProgressView("ページを読み込み中…")
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            if total > 0 {
                HStack {
                    pageButton("前のページ", icon: "chevron.left", enabled: page > 1) { page -= 1 }
                    Spacer()
                    Button("\(page) / \(total)") {
                        input = ""
                        askingPage = true
                    }
                    .monospacedDigit()
                    .frame(minHeight: 44)
                    .accessibilityHint("ページを指定して移動")
                    Spacer()
                    pageButton("次のページ", icon: "chevron.right", enabled: page < total) { page += 1 }
                }
                .padding(.horizontal, 16)
            }
        }
        .task(id: attempt) { await open() }
        .task(id: "\(total)|\(page)|\(attempt)") { await show() }
        .alert("ページを指定", isPresented: $askingPage) {
            TextField("1〜\(total)", text: $input).keyboardType(.numberPad)
            Button("移動") {
                if let n = Int(input) { page = min(max(1, n), total) }
            }
            Button("キャンセル", role: .cancel) {}
        }
    }

    private func pageButton(_ label: String, icon: String, enabled: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon).frame(width: 44, height: 44)
        }
        .disabled(!enabled)
        .accessibilityLabel(label)
    }

    private func open() async {
        failed = false
        let remote = pdf ?? RemotePDF(request: request, size: size)
        pdf = remote
        let count = await remote.pageCount()
        if Task.isCancelled { return }
        total = count
        failed = count == 0
        if count > 0 { page = min(max(1, page), count) }
    }

    private func show() async {
        guard total > 0, let pdf else { return }
        data = nil
        failed = false
        let result = await pdf.pageData(page)
        if Task.isCancelled { return }
        data = result
        failed = result == nil
    }
}

private struct SinglePageView: UIViewRepresentable {
    let data: Data

    func makeUIView(context: Context) -> PDFView {
        let view = PDFView()
        view.displayMode = .singlePage
        view.backgroundColor = .secondarySystemBackground
        return view
    }

    func updateUIView(_ view: PDFView, context: Context) {
        view.document = PDFDocument(data: data)
        view.autoScales = true
    }
}
