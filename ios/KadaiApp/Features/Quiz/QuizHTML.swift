import KadaiCore
import SwiftUI
import UIKit
import WebKit

/// 画像を読み込んでよい先（Canvas 本体・Instructure の配信元・ファイルの保存先）
enum QuizImage {
    static let suffixes = ["instructure.com", "inscloudgate.net", "instructuremedia.com", "cloudfront.net", "amazonaws.com"]

    static func url(_ src: String, canvasBase: URL) -> URL? {
        let raw = src.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty, let url = URL(string: raw, relativeTo: canvasBase)?.absoluteURL,
              url.scheme == "https", let host = url.host?.lowercased() else { return nil }
        let allowed = host == canvasBase.host?.lowercased() || suffixes.contains { host.hasSuffix(".\($0)") }
        return allowed ? url : nil
    }
}

/// 問題文・選択肢の HTML。画像・表・数式などがない簡単なものは文字で、あるものは小さな Web の表示で出す。
struct QuizHTML: View {
    let html: String
    let canvasBase: URL
    var interactive = true
    @State private var height: CGFloat = 32

    private var needsWeb: Bool {
        html.range(of: #"<(img|table|math|sup|sub|pre|iframe|video|audio|svg)\b"#, options: [.regularExpression, .caseInsensitive]) != nil
    }

    var body: some View {
        if needsWeb {
            QuizWebText(html: html, canvasBase: canvasBase, height: $height)
                .frame(height: height)
                .allowsHitTesting(interactive)
        } else {
            let blocks = HTMLText.parse(html)
            VStack(alignment: .leading, spacing: 6) {
                ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                    switch block {
                    case .heading(_, let spans):
                        Text(AssignmentDetailView.attributed(spans)).font(.headline)
                    case .paragraph(let spans):
                        Text(AssignmentDetailView.attributed(spans))
                    case .listItem(let marker, let spans):
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Text(marker)
                            Text(AssignmentDetailView.attributed(spans))
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .multilineTextAlignment(.leading)
        }
    }
}

/// 先生が書いた HTML を表示する。script は動かさず、画像は許した先からだけ読み、ページは移動しない。
private struct QuizWebText: UIViewRepresentable {
    let html: String
    let canvasBase: URL
    @Binding var height: CGFloat

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.defaultWebpagePreferences.allowsContentJavaScript = false
        config.websiteDataStore = .nonPersistent()
        let view = WKWebView(frame: .zero, configuration: config)
        view.isOpaque = false
        view.backgroundColor = .clear
        view.scrollView.backgroundColor = .clear
        view.scrollView.isScrollEnabled = false
        view.navigationDelegate = context.coordinator
        context.coordinator.observation = view.scrollView.observe(\.contentSize, options: [.new]) { _, change in
            guard let size = change.newValue, size.height > 1 else { return }
            DispatchQueue.main.async {
                if abs(height - size.height) > 1 { height = size.height }
            }
        }
        return view
    }

    func updateUIView(_ view: WKWebView, context: Context) {
        guard context.coordinator.loaded != html else { return }
        context.coordinator.loaded = html
        context.coordinator.allowsLoad = true
        view.loadHTMLString(page, baseURL: canvasBase)
    }

    private var page: String {
        let hosts = QuizImage.suffixes.map { "https://*.\($0)" } + ["https://\(canvasBase.host ?? "")"]
        // 色の指定は、暗い画面で読めなくなるので落とす
        let body = html.replacingOccurrences(of: #"\sstyle\s*=\s*("[^"]*"|'[^']*')"#, with: "", options: [.regularExpression, .caseInsensitive])
        return """
        <!doctype html><html><head><meta charset="utf-8">
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src \(hosts.joined(separator: " ")) data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
        <meta name="referrer" content="no-referrer">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
        :root { color-scheme: light dark; }
        body { margin: 0; font: -apple-system-body; color: -apple-system-label; background: transparent; overflow-wrap: break-word; }
        p { margin: 0 0 .5em; } p:last-child { margin-bottom: 0; }
        img { max-width: 100%; height: auto; }
        table { display: block; max-width: 100%; overflow-x: auto; border-collapse: collapse; }
        td, th { border: 1px solid #888; padding: 4px 8px; }
        pre { white-space: pre-wrap; }
        @media (prefers-color-scheme: dark) { img.equation_image { filter: invert(1); } }
        </style></head><body>\(body)</body></html>
        """
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate {
        var loaded: String?
        var observation: NSKeyValueObservation?
        /// こちらで読み込んだ1回だけを通す（本文の中の自動の移動は止める）
        var allowsLoad = false

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
            if allowsLoad, action.navigationType == .other {
                allowsLoad = false
                return .allow
            }
            if action.navigationType == .linkActivated, let url = action.request.url, url.scheme == "https" {
                if await UIApplication.shared.open(url) { AppModel.shared.noteExternalLink(url) }
            }
            return .cancel
        }
    }
}
