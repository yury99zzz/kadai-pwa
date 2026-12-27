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
        case images([UIImage], names: [String])
        case pdfs([Data], names: [String])
        case empty
    }

    private static func extractInputs(from context: NSExtensionContext?) async -> SharedPayload {
        guard let items = context?.inputItems as? [NSExtensionItem] else { return .empty }
        var images: [UIImage] = []
        var pdfs: [Data] = []
        var imageNames: [String] = []
        var pdfNames: [String] = []

        for item in items {
            for provider in item.attachments ?? [] {
                if provider.hasItemConformingToTypeIdentifier(UTType.pdf.identifier),
                   let data = await loadPDFData(from: provider) {
                    pdfs.append(data)
                    pdfNames.append(provider.suggestedName ?? "資料")
                } else if provider.hasItemConformingToTypeIdentifier(UTType.image.identifier),
                          let img = await loadImage(from: provider) {
                    images.append(img)
                    imageNames.append(provider.suggestedName ?? "写真")
                }
            }
        }

        if !pdfs.isEmpty {
            return .pdfs(Array(pdfs.prefix(MultipartFormData.maxFiles)), names: Array(pdfNames.prefix(MultipartFormData.maxFiles)))
        }
        if !images.isEmpty {
            return .images(Array(images.prefix(MultipartFormData.maxFiles)), names: Array(imageNames.prefix(MultipartFormData.maxFiles)))
        }
        return .empty
    }

    private static func loadImage(from provider: NSItemProvider) async -> UIImage? {
        await withCheckedContinuation { continuation in
            provider.loadItem(forTypeIdentifier: UTType.image.identifier, options: nil) { item, _ in
                if let img = item as? UIImage {
                    continuation.resume(returning: img)
                } else if let url = item as? URL,
                          let data = try? Data(contentsOf: url),
                          let img = UIImage(data: data) {
                    continuation.resume(returning: img)
                } else if let data = item as? Data,
                          let img = UIImage(data: data) {
                    continuation.resume(returning: img)
                } else {
                    continuation.resume(returning: nil)
                }
            }
        }
    }

    private static func loadPDFData(from provider: NSItemProvider) async -> Data? {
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
