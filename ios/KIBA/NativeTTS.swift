// 키바 목소리(서버 /v1/tts mp3·m4a)를 앱이 직접 재생한다.
// 웹(WKWebView) <audio>로 틀면 재생할 때마다 오디오 세션이 바뀌어 받아쓰기 엔진이 잠깐 끊기므로(0.5~1.5초 못 들음),
// 받아쓰기와 같은 .playAndRecord 세션에서 AVAudioPlayer로 튼다. 웹은 window.kibaTtsDone(id, ok)로 끝을 받는다.
import AVFoundation
import WebKit

final class NativeTTS: NSObject, AVAudioPlayerDelegate {
    weak var web: WKWebView?
    private var player: AVAudioPlayer?
    private var id = 0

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

    func stop() {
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
