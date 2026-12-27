import SwiftUI
import UIKit

/// 横に払う操作。動き出しが横の時だけ始めるので、縦のスクロールとは取り合わない。
/// 始まると、指の下のボタンの押下は取り消される（払ったのに行が開く、を防ぐ）。
struct HorizontalSwipe: UIGestureRecognizerRepresentable {
    /// 指を離した時の移動量（右と下が正）
    let onEnded: (CGSize) -> Void

    func makeCoordinator(converter: CoordinateSpaceConverter) -> Coordinator { Coordinator() }

    func makeUIGestureRecognizer(context: Context) -> UIPanGestureRecognizer {
        let pan = UIPanGestureRecognizer()
        pan.maximumNumberOfTouches = 1
        pan.delegate = context.coordinator
        return pan
    }

    func handleUIGestureRecognizerAction(_ recognizer: UIPanGestureRecognizer, context: Context) {
        guard recognizer.state == .ended else { return }
        let moved = recognizer.translation(in: recognizer.view)
        onEnded(CGSize(width: moved.x, height: moved.y))
    }

    final class Coordinator: NSObject, UIGestureRecognizerDelegate {
        func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
            guard let pan = gestureRecognizer as? UIPanGestureRecognizer else { return true }
            let velocity = pan.velocity(in: pan.view)
            return abs(velocity.x) > abs(velocity.y) * 1.5
        }
    }
}
