// 키바 목소리(서버 /v1/tts mp3·m4a)를 앱이 직접 재생한다.
// 웹(WKWebView) <audio>로 틀면 재생할 때마다 오디오 세션이 바뀌어 받아쓰기 엔진이 잠깐 끊기므로(0.5~1.5초 못 들음),
// 받아쓰기와 같은 .playAndRecord 세션에서 AVAudioPlayer로 튼다. 웹은 window.kibaTtsDone(id, ok)로 끝을 받는다.
import AVFoundation
import WebKit

final class NativeTTS: NSObject, AVAudioPlayerDelegate, AVSpeechSynthesizerDelegate {
    weak var web: WKWebView?
    private var player: AVAudioPlayer?
    private var id = 0
    private let synth = AVSpeechSynthesizer()
    private var utter: AVSpeechUtterance?

    override init() {
        super.init()
        synth.delegate = self
        synth.usesApplicationAudioSession = true  // 받아쓰기와 같은 .playAndRecord 세션 그대로 (끊김 없음)
    }

    // 아이폰 한국어 음성 중 가장 좋은 것 (프리미엄 > 고품질 > 기본). 서버 목소리(맥 Yuna)와 같은 계열
    static let voice: AVSpeechSynthesisVoice? = {
        let ko = AVSpeechSynthesisVoice.speechVoices().filter { $0.language == "ko-KR" }
        return ko.max { a, b in a.quality.rawValue < b.quality.rawValue } ?? AVSpeechSynthesisVoice(language: "ko-KR")
    }()

    // 서버에서 소리 파일을 만들어 받는 1.2초 없이 바로 읽음
    func speak(id: Int, text: String, rate: Float) {
        stop()
        self.id = id
        let u = AVSpeechUtterance(string: text)
        u.voice = Self.voice
        u.rate = min(0.62, max(0.35, AVSpeechUtteranceDefaultSpeechRate * rate))
        utter = u
        synth.speak(u)
    }

    func speechSynthesizer(_ s: AVSpeechSynthesizer, didFinish u: AVSpeechUtterance) {
        guard u === utter else { return }
        utter = nil
        done(id, true)
    }

    func play(id: Int, b64: String, rate: Float) {
        stop()
        self.id = id
        guard let d = Data(base64Encoded: b64), let p = try? AVAudioPlayer(data: d) else { done(id, false); return }
        p.delegate = self
        p.enableRate = rate != 1
        p.rate = rate
        player = p
        if !p.play() { player = nil; done(id, false) }
    }

    // 말하는 중 '키바야' 점수가 애매하면(0.55~기준) 0.9초 멈춰 다음 창을 또렷하게 들음 (앱 11판, 웹 mwHold)
    func pause() {
        if let p = player, p.isPlaying { p.pause() }
        if synth.isSpeaking { synth.pauseSpeaking(at: .immediate) }
    }

    func resume() {
        if let p = player, !p.isPlaying { p.play() }
        if synth.isPaused { synth.continueSpeaking() }
    }

    func stop() {
        utter = nil
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
        player?.delegate = nil
        player?.stop()
        player = nil
    }

    func audioPlayerDidFinishPlaying(_ p: AVAudioPlayer, successfully ok: Bool) {
        guard p === player else { return }
        player = nil
        done(id, ok)
    }

    func audioPlayerDecodeErrorDidOccur(_ p: AVAudioPlayer, error: Error?) {
        guard p === player else { return }
        player = nil
        done(id, false)
    }

    private func done(_ i: Int, _ ok: Bool) {
        DispatchQueue.main.async { self.web?.evaluateJavaScript("window.kibaTtsDone && window.kibaTtsDone(\(i), \(ok))", completionHandler: nil) }
    }
}
