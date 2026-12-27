import AVFoundation
import Foundation

/// 英単語・英文解答例を iOS 標準の AVSpeechSynthesizer（米語音声）で読み上げる。
@MainActor
final class EnglishSpeechPlayer: NSObject, ObservableObject, AVSpeechSynthesizerDelegate {
    @Published private(set) var speakingId: String?

    private let synthesizer = AVSpeechSynthesizer()
    private let voice = AVSpeechSynthesisVoice(language: "en-US")

    /// 今読み上げている発話。止めた後や次の発話の後に届く知らせを見分ける
    private var currentUtterance: ObjectIdentifier?

    override init() {
        super.init()
        synthesizer.delegate = self
    }

    func toggle(id: String, text: String) {
        if speakingId == id && synthesizer.isSpeaking {
            stop()
            return
        }
        // すぐ次を読むので、音声セッションは解除しない
        halt()

        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playback, mode: .spokenAudio, options: [.duckOthers])
            try session.setActive(true)
        } catch {
            // 音声セッション設定に失敗しても再生自体は試す
        }

        let utterance = AVSpeechUtterance(string: text)
        utterance.voice = voice
        utterance.rate = 0.46
        speakingId = id
        currentUtterance = ObjectIdentifier(utterance)
        synthesizer.speak(utterance)
    }

    func stop() {
        halt()
        deactivate()
    }

    private func halt() {
        if synthesizer.isSpeaking {
            synthesizer.stopSpeaking(at: .immediate)
        }
        speakingId = nil
        currentUtterance = nil
    }

    /// 読み終えたら、小さくしていた他のアプリの音を戻す
    private func deactivate() {
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    private func ended(_ utterance: ObjectIdentifier) {
        // 別の発話を読んでいる間は、何もしない
        if let currentUtterance, currentUtterance != utterance { return }
        currentUtterance = nil
        speakingId = nil
        deactivate()
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        let finished = ObjectIdentifier(utterance)
        Task { @MainActor [weak self] in
            self?.ended(finished)
        }
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        let cancelled = ObjectIdentifier(utterance)
        Task { @MainActor [weak self] in
            self?.ended(cancelled)
        }
    }
}
