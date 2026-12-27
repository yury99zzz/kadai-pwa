import SwiftUI
import UIKit
import UniformTypeIdentifiers
import KadaiCore

/// 写真アプリやファイルアプリ、外部スキャナから共有された画像 / PDF を受け取る Share Extension。
final class ShareViewController: UIViewController {
    override func viewDidLoad() {
        super.viewDidLoad()

        let context = self.extensionContext
        let rootView = ShareSubmissionView(
            loadSharedItems: {
                await Self.extractInputs(from: context)
            },
            onBusyChange: { [weak self] busy in
                // 送っている間は、下へ払っても閉じないようにする
                self?.isModalInPresentation = busy
            },
            onClose: { [weak self] in
                self?.extensionContext?.completeRequest(returningItems: nil)
            }
        )

        let host = UIHostingController(rootView: rootView)
        addChild(host)
        host.view.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(host.view)
        NSLayoutConstraint.activate([
            host.view.topAnchor.constraint(equalTo: view.topAnchor),
            host.view.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            host.view.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            host.view.trailingAnchor.constraint(equalTo: view.trailingAnchor),
        ])
        host.didMove(toParent: self)
    }

    enum SharedPayload {
        /// 写真は圧縮したままの形で持つ（共有拡張はメモリが少ない）
        case photos([Data], names: [String])
        case pdfs([Data], names: [String])
        case empty
    }

    struct SharedInput {
        var payload: SharedPayload = .empty
        /// 使わなかったものがある時の知らせ
        var notice: String?
    }

    private static func extractInputs(from context: NSExtensionContext?) async -> SharedInput {
        guard let items = context?.inputItems as? [NSExtensionItem] else { return SharedInput() }
        let providers = items.flatMap { $0.attachments ?? [] }
        let pdfType = UTType.pdf.identifier
        let imageType = UTType.image.identifier
        let pdfProviders = providers.filter { $0.hasItemConformingToTypeIdentifier(pdfType) }
        let imageProviders = providers.filter {
            !$0.hasItemConformingToTypeIdentifier(pdfType) && $0.hasItemConformingToTypeIdentifier(imageType)
        }
        // PDF がある時は PDF だけを使う
        let usesPDF = !pdfProviders.isEmpty
        let targets = usesPDF ? pdfProviders : imageProviders

        var files: [Data] = []
        var names: [String] = []
        var failed = 0
        for provider in targets.prefix(MultipartFormData.maxFiles) {
            let data: Data?
            if usesPDF {
                data = await loadPDFData(from: provider)
            } else {
                data = await loadPhoto(from: provider)
            }
            if let data {
                files.append(data)
                names.append(provider.suggestedName ?? (usesPDF ? "資料" : "写真"))
            } else {
                failed += 1
            }
        }

        var notes: [String] = []
        if usesPDF && !imageProviders.isEmpty {
            notes.append("PDF と写真が混ざっていたので、PDF だけを使います（写真 \(imageProviders.count) 枚は含みません）。")
        }
        if targets.count > MultipartFormData.maxFiles {
            notes.append("\(MultipartFormData.maxFiles) 件を超える分は含みません。")
        }
        if failed > 0 {
            notes.append("\(failed) 件は読み込めませんでした。順番と中身を確かめてください。")
        }
        let notice = notes.isEmpty ? nil : notes.joined(separator: "\n")

        if files.isEmpty { return SharedInput(notice: notice) }
        let payload: SharedPayload = usesPDF ? .pdfs(files, names: names) : .photos(files, names: names)
        return SharedInput(payload: payload, notice: notice)
    }

    nonisolated private static func loadPhoto(from provider: NSItemProvider) async -> Data? {
        // まずファイルの中身のまま受け取り、大きい写真はここで縮める
        let direct: Data? = await withCheckedContinuation { continuation in
            _ = provider.loadDataRepresentation(forTypeIdentifier: UTType.image.identifier) { data, _ in
                continuation.resume(returning: data.flatMap { UploadBuilder.shrinkPhoto($0) })
            }
        }
        if let direct { return direct }
        // 画面の切り抜きのように、画像そのものが渡される場合
        return await withCheckedContinuation { continuation in
            provider.loadItem(forTypeIdentifier: UTType.image.identifier, options: nil) { item, _ in
                var raw: Data?
                if let image = item as? UIImage {
                    raw = image.jpegData(compressionQuality: 0.9)
                } else if let url = item as? URL {
                    raw = try? Data(contentsOf: url, options: .mappedIfSafe)
                } else if let data = item as? Data {
                    raw = data
                }
                continuation.resume(returning: raw.flatMap { UploadBuilder.shrinkPhoto($0) })
            }
        }
    }

    nonisolated private static func loadPDFData(from provider: NSItemProvider) async -> Data? {
        await withCheckedContinuation { continuation in
            provider.loadItem(forTypeIdentifier: UTType.pdf.identifier, options: nil) { item, _ in
                if let data = item as? Data, data.starts(with: Data("%PDF-".utf8)) {
                    continuation.resume(returning: data)
                } else if let url = item as? URL {
                    let scoped = url.startAccessingSecurityScopedResource()
                    defer { if scoped { url.stopAccessingSecurityScopedResource() } }
                    if let data = try? Data(contentsOf: url), data.starts(with: Data("%PDF-".utf8)) {
                        continuation.resume(returning: data)
                    } else {
                        continuation.resume(returning: nil)
                    }
                } else {
                    continuation.resume(returning: nil)
                }
            }
        }
    }
}
