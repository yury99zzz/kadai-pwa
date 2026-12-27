import AVFoundation
import SwiftUI
import UIKit
import VisionKit

/// VisionKit の書類スキャナ（自動四隅認識・台形補正・影除去）。
/// カメラが使えない時は黙って閉じず、理由と次の操作を出す。
struct DocumentScannerView: View {
    static var isSupported: Bool {
        VNDocumentCameraViewController.isSupported
    }

    let onScan: ([UIImage]) -> Void
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @Environment(\.scenePhase) private var scenePhase
    @State private var access = Access.checking

    private enum Access { case checking, ready, denied, failed }

    init(onScan: @escaping ([UIImage]) -> Void) {
        self.onScan = onScan
    }

    var body: some View {
        content
            .task { await check() }
            // 「設定」で許可して戻ってきた時は、そのまま撮れるようにする
            .onChange(of: scenePhase) { _, phase in
                if phase == .active, access == .denied { Task { await check() } }
            }
    }

    @ViewBuilder
    private var content: some View {
        switch access {
        case .checking:
            ProgressView()
        case .ready:
            DocumentCamera(onScan: onScan, close: { dismiss() }, fail: { access = .failed })
                .ignoresSafeArea()
        case .denied:
            unavailable("iPhone の「設定」で、このアプリのカメラを許可してください。", showsSettings: true)
        case .failed:
            unavailable("スキャンできませんでした。閉じて、もう一度試してください。写真を選んで提出することもできます。", showsSettings: false)
        }
    }

    private func unavailable(_ text: String, showsSettings: Bool) -> some View {
        ContentUnavailableView {
            Label("カメラを使えません", systemImage: "camera")
        } description: {
            Text(text)
        } actions: {
            if showsSettings {
                Button("設定を開く") {
                    if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                }
                .buttonStyle(.kadaiPrimary)
            }
            Button("閉じる") { dismiss() }
                .buttonStyle(.kadaiSecondary)
        }
    }

    private func check() async {
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            access = .ready
        case .notDetermined:
            access = await AVCaptureDevice.requestAccess(for: .video) ? .ready : .denied
        default:
            access = .denied
        }
    }
}

private struct DocumentCamera: UIViewControllerRepresentable {
    let onScan: ([UIImage]) -> Void
    let close: () -> Void
    let fail: () -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(onScan: onScan, close: close, fail: fail)
    }

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let vc = VNDocumentCameraViewController()
        vc.delegate = context.coordinator
        return vc
    }

    func updateUIViewController(_ uiViewController: VNDocumentCameraViewController, context: Context) {}

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        let onScan: ([UIImage]) -> Void
        let close: () -> Void
        let fail: () -> Void

        init(onScan: @escaping ([UIImage]) -> Void, close: @escaping () -> Void, fail: @escaping () -> Void) {
            self.onScan = onScan
            self.close = close
            self.fail = fail
        }

        func documentCameraViewController(
            _ controller: VNDocumentCameraViewController,
            didFinishWith scan: VNDocumentCameraScan
        ) {
            var images: [UIImage] = []
            images.reserveCapacity(scan.pageCount)
            for idx in 0..<scan.pageCount {
                images.append(scan.imageOfPage(at: idx))
            }
            onScan(images)
            close()
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) {
            close()
        }

        func documentCameraViewController(
            _ controller: VNDocumentCameraViewController,
            didFailWithError error: Error
        ) {
            fail()
        }
    }
}
