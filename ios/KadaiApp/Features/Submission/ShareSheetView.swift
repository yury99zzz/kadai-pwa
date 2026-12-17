import SwiftUI
import UIKit
import KadaiCore

/// 生成済み PDF を正確な日本語ファイル名で iOS 共有シート（Canvas アプリ / ファイル等）へ渡す。
struct ShareSheetView: UIViewControllerRepresentable {
    let files: [PDFUploadFile]
    let onComplete: () -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(onComplete: onComplete)
    }

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let urls = context.coordinator.writeTemporaryFiles(files)
        let vc = UIActivityViewController(activityItems: urls, applicationActivities: nil)
        vc.completionWithItemsHandler = { _, _, _, _ in
            context.coordinator.cleanup()
            onComplete()
        }
        return vc
    }

    func updateUIViewController(_ uiViewController: UIActivityViewController, context: Context) {}

    final class Coordinator {
        let onComplete: () -> Void
        private var tempDir: URL?

        init(onComplete: @escaping () -> Void) {
            self.onComplete = onComplete
        }

        func writeTemporaryFiles(_ files: [PDFUploadFile]) -> [URL] {
            cleanup()
            let dir = FileManager.default.temporaryDirectory
                .appendingPathComponent("kadai-share-\(UUID().uuidString)", isDirectory: true)
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            self.tempDir = dir

            var urls: [URL] = []
            for file in files {
                let target = dir.appendingPathComponent(file.name)
                if (try? file.data.write(to: target, options: .atomic)) != nil {
                    urls.append(target)
                }
            }
            return urls
        }

        func cleanup() {
            if let dir = tempDir {
                try? FileManager.default.removeItem(at: dir)
                tempDir = nil
            }
        }

        deinit {
            cleanup()
        }
    }
}
