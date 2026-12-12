// 키바 시연용 iOS 껍데기: 고정 주소의 키바 웹 화면을 WKWebView로 띄운다.
// - 마이크는 앱 권한(처음 한 번)으로 처리하고, 웹의 마이크 허용 창은 자동 허용
// - 키바 대화(음성·LLM)는 주문을 하지 않는다. 주문은 웹의 주문 화면에서 사람이 확인 창까지 직접 누른 모의투자만 (CLAUDE.md 규칙 그대로)
import SwiftUI
import WebKit
import AVFoundation
import Speech
import LocalAuthentication
import Security
import AudioToolbox
import AppIntents

@main
struct KIBAApp: App {
    init() {
        let s = AVAudioSession.sharedInstance()
        try? s.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetooth, .allowBluetoothA2DP])
        // 무음 스위치 확인(SilentSwitch)은 무음 시스템 사운드가 바로 끝나는지로 봄. 마이크가 듣는 중엔 iOS가 시스템 사운드를 안 틀어서 스위치와 상관없이 '무음'으로 나오던 것 (앱 10판)
        if #available(iOS 13.0, *) { try? s.setAllowHapticsAndSystemSoundsDuringRecording(true) }
        try? s.setActive(true)
        // 마이크 권한은 키바 화면의 '마이크 허용하기' 버튼에서 묻는다 (거부하면 키바 화면에 못 들어감)
        UIApplication.shared.isIdleTimerDisabled = true  // 시연 중 화면 꺼짐 방지
    }
    var body: some Scene {
        WindowGroup { RootView().ignoresSafeArea().statusBarHidden(false) }
    }
}

struct RootView: View {
    @State private var offline = false
    var body: some View {
        ZStack {
            KibaWebView(offline: $offline)
            if offline {
                VStack(spacing: 16) {
                    Image("LaunchKiba").resizable().scaledToFit().frame(width: 140)
                    Text("서버에 연결하는 중…").font(.system(size: 19, weight: .bold))
                    Text("맥 서버와 인터넷 연결을 확인해 주세요").font(.system(size: 15)).foregroundColor(.secondary)
                    ProgressView()
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color.white)
            }
        }
    }
}

enum Mic {
    static var state: String {
        if #available(iOS 17.0, *) {
            switch AVAudioApplication.shared.recordPermission {
            case .granted: return "granted"
            case .denied: return "denied"
            default: return "undetermined"
            }
        }
        switch AVAudioSession.sharedInstance().recordPermission {
        case .granted: return "granted"
        case .denied: return "denied"
        default: return "undetermined"
        }
    }
    static func request(_ done: @escaping () -> Void) {
        if #available(iOS 17.0, *) {
            AVAudioApplication.requestRecordPermission { _ in DispatchQueue.main.async(execute: done) }
        } else {
            AVAudioSession.sharedInstance().requestRecordPermission { _ in DispatchQueue.main.async(execute: done) }
        }
    }
}

enum Config {
    static var url: URL {
        let base = (Bundle.main.object(forInfoDictionaryKey: "KIBABaseURL") as? String) ?? ""
        let token = (Bundle.main.object(forInfoDictionaryKey: "KIBAToken") as? String) ?? ""
        var c = URLComponents(string: base.isEmpty ? "https://node.taila69fc5.ts.net/app/voice/" : base)!
        var q = [URLQueryItem(name: "app", value: "1"), URLQueryItem(name: "native", value: "1")]
        if !token.isEmpty, !token.hasPrefix("$(") { q.append(URLQueryItem(name: "token", value: token)) }
        c.queryItems = q
        return c.url!
    }
}

struct KibaWebView: UIViewRepresentable {
    @Binding var offline: Bool

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.allowsInlineMediaPlayback = true
        cfg.mediaTypesRequiringUserActionForPlayback = []
        cfg.userContentController.add(context.coordinator, name: "haptic")
        cfg.userContentController.add(context.coordinator, name: "mic")
        cfg.userContentController.add(context.coordinator, name: "stt")
        cfg.userContentController.add(context.coordinator, name: "auth")  // 주문 Face ID (앱 7판)
        cfg.userContentController.add(context.coordinator, name: "tts")  // 키바 목소리 앱에서 재생 (NativeTTS)  // 아이폰 자체 음성 인식 (NativeSTT)
        // 페이지가 시작될 때 마이크 권한 상태를 알려 줌 (웹의 micOk가 이 값을 봄)
        cfg.userContentController.addUserScript(WKUserScript(source: "window.KIBA_MIC='\(Mic.state)';window.KIBA_SR='\(NativeSTT.state)';window.KIBA_APPV=13;",
                                                             injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let wv = WKWebView(frame: .zero, configuration: cfg)
        wv.navigationDelegate = context.coordinator
        wv.uiDelegate = context.coordinator
        wv.scrollView.bounces = false
        wv.scrollView.contentInsetAdjustmentBehavior = .never
        wv.allowsLinkPreview = false
        wv.allowsBackForwardNavigationGestures = false
        wv.isOpaque = false
        wv.backgroundColor = .white
        if #available(iOS 16.4, *) { wv.isInspectable = true }  // 맥 Safari 개발자 메뉴로 확인 가능
        context.coordinator.web = wv
        context.coordinator.stt.web = wv
        context.coordinator.tts.web = wv
        // 설정에서 마이크를 바꾸고 돌아오면 바로 반영
        NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak coord = context.coordinator] _ in
            coord?.pushMic()
            coord?.web?.evaluateJavaScript("window.kibaBg && window.kibaBg(false)", completionHandler: nil)
        }
        // 화면 잠금·앱 내리기·전화 등으로 비활성이 되면 마이크와 받아쓰기를 바로 끈다 (앱 8판).
        // 전에는 '키바야' 대기가 잠금 화면에서도 계속 돌아 주변 대화까지 받아썼음. 다시 열면 웹이 대기를 다시 켬
        for name in [UIApplication.willResignActiveNotification, UIApplication.didEnterBackgroundNotification] {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { [weak coord = context.coordinator] _ in
                guard let coord else { return }
                coord.web?.evaluateJavaScript("window.kibaBg && window.kibaBg(true)", completionHandler: nil)
                coord.stt.stop()
            }
        }
        // 시리에서 넘어온 질문: 웹이 떠 있으면 바로, 아직 안 떴으면 didFinish에서
        NotificationCenter.default.addObserver(forName: SiriAsk.note, object: nil, queue: .main) { [weak coord = context.coordinator] _ in coord?.pushSiri() }
        wv.load(URLRequest(url: Config.url))
        return wv
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {}

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        let parent: KibaWebView
        weak var web: WKWebView?
        let stt = NativeSTT()
        let tts = NativeTTS()
        private var retry: Timer?
        init(_ p: KibaWebView) { parent = p }

        // 웹의 마이크 요청은 앱 권한으로 이미 받았으므로 바로 허용 (Safari식 허용 창 없음)
        @available(iOS 15.0, *)
        func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                     initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                     decisionHandler: @escaping (WKPermissionDecision) -> Void) {
            decisionHandler(.grant)
        }

        func pushMic() {
            web?.evaluateJavaScript("window.KIBA_SR='\(NativeSTT.state)';window.kibaMic && window.kibaMic('\(Mic.state)')", completionHandler: nil)
            pushSilent()
        }
        private var silentTimer: Timer?
        func pushSilent() {  // 무음 스위치 상태를 웹에 (앱 7판). 10초마다 다시 확인
            SilentSwitch.check { [weak self] muted in self?.web?.evaluateJavaScript("window.kibaSilent && window.kibaSilent(\(muted))", completionHandler: nil) }
            if silentTimer == nil { silentTimer = Timer.scheduledTimer(withTimeInterval: 10, repeats: true) { [weak self] _ in self?.pushSilent() } }
        }

        func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) {
            if m.name == "tts" {
                let o = m.body as? [String: Any] ?? [:]
                if (o["cmd"] as? String) == "say", let t = o["text"] as? String {
                    tts.speak(id: (o["id"] as? NSNumber)?.intValue ?? 0, text: t, rate: (o["rate"] as? NSNumber)?.floatValue ?? 1)
                } else if (o["cmd"] as? String) == "play", let b = o["b64"] as? String {
                    tts.play(id: (o["id"] as? NSNumber)?.intValue ?? 0, b64: b, rate: (o["rate"] as? NSNumber)?.floatValue ?? 1)
                } else if (o["cmd"] as? String) == "pause" { tts.pause()
                } else if (o["cmd"] as? String) == "resume" { tts.resume()
                } else { tts.stop() }
                return
            }
            if m.name == "stt" {
                let o = m.body as? [String: Any] ?? [:]
                switch o["cmd"] as? String {
                case "start": stt.start(words: o["words"] as? [String] ?? [], keep: o["keep"] as? Bool ?? false)
                case "reset": stt.reset()
                case "mode": stt.mode(srv: o["srv"] as? Bool ?? false)
                case "wake": stt.wake.load()  // '키바야' 전용 모델을 서버에서 (다시) 받음
                case "rec": stt.record(o["on"] as? Bool ?? false)  // 설정 › 호출어 녹음
                case "aec": stt.echo(o["on"] as? Bool ?? false)  // 설정 › 에코 제거 (앱 5판)
                case "lm": stt.lm(o["on"] as? Bool ?? true, wake: o["wake"] as? Bool)  // 키바 전용 언어 모델 켜기/끄기 (앱 9판)
                case "lmload": stt.loadLM()
                case "clip": stt.clip(id: o["id"] as? String ?? "", sec: o["sec"] as? Double ?? 2.5)  // 내 목소리에만 반응: 깨기 전 최근 소리 (앱 13판)
                case "pace": stt.pace(o["slow"] as? Bool ?? false)  // 편하게 듣기
                default: stt.stop()
                }
                return
            }
            if m.name == "auth" {  // 주문 확인: Face ID(안 되면 기기 암호)로 열어야 키체인에 둔 키바 주문 비밀번호를 웹에 돌려줌
                let o = m.body as? [String: Any] ?? [:]
                switch o["cmd"] as? String {
                case "save": OrderPin.save(o["pin"] as? String ?? "")
                case "clear": OrderPin.clear()
                case "has": web?.evaluateJavaScript("window.kibaAuth && window.kibaAuth('has', \(OrderPin.load() != nil))", completionHandler: nil)
                default:
                    let ctx = LAContext(); var err: NSError?
                    guard OrderPin.load() != nil, ctx.canEvaluatePolicy(.deviceOwnerAuthentication, error: &err) else {
                        web?.evaluateJavaScript("window.kibaAuth && window.kibaAuth('fail', '')", completionHandler: nil); return
                    }
                    ctx.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "키바 주문을 확인해요") { ok, _ in
                        DispatchQueue.main.async { [weak self] in
                            let pin = ok ? (OrderPin.load() ?? "") : ""
                            self?.web?.evaluateJavaScript("window.kibaAuth && window.kibaAuth('\(ok ? "ok" : "fail")', '\(pin)')", completionHandler: nil)
                        }
                    }
                }
                return
            }
            if m.name == "mic" {
                if (m.body as? String) == "settings" {
                    if let u = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(u) }
                } else if Mic.state == "undetermined" || NativeSTT.state == "undetermined" {
                    // 마이크 → 음성 인식 순서로 둘 다 물음 (둘 다 허용해야 키바를 쓸 수 있음)
                    let askSR = { SFSpeechRecognizer.requestAuthorization { _ in DispatchQueue.main.async { [weak self] in self?.pushMic() } } }
                    if Mic.state == "undetermined" {
                        Mic.request { if NativeSTT.state == "undetermined" { askSR() } else { self.pushMic() } }
                    } else { askSR() }
                } else {
                    pushMic()
                }
                return
            }
            if (m.body as? String) == "vibrate" { AudioServicesPlaySystemSound(kSystemSoundID_Vibrate); return }  // 알림: 진짜 진동 (앱 7판)
            let style: UIImpactFeedbackGenerator.FeedbackStyle = (m.body as? String) == "heavy" ? .heavy : .medium
            UIImpactFeedbackGenerator(style: style).impactOccurred()
        }

        func pushSiri() {
            guard let q = SiriAsk.pending, let web, !web.isLoading else { return }
            SiriAsk.pending = nil
            guard let d = try? JSONSerialization.data(withJSONObject: [q]), let j = String(data: d, encoding: .utf8) else { return }
            web.evaluateJavaScript("window.kibaSiri && window.kibaSiri(\(j)[0])", completionHandler: nil)
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            retry?.invalidate(); retry = nil
            pushMic()  // 새로고침 뒤에도 최신 권한 상태로
            if SiriAsk.pending != nil { DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { self.pushSiri() } }
            DispatchQueue.main.async { self.parent.offline = false }
        }
        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { failed() }
        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { failed() }
        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { webView.reload() }

        private func failed() {
            DispatchQueue.main.async { self.parent.offline = true }
            guard retry == nil else { return }
            retry = Timer.scheduledTimer(withTimeInterval: 4, repeats: true) { [weak self] _ in
                self?.web?.load(URLRequest(url: Config.url))
            }
        }

        // 외부 링크는 Safari로
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            if let u = action.request.url, action.navigationType == .linkActivated, u.host != Config.url.host {
                UIApplication.shared.open(u); decisionHandler(.cancel); return
            }
            decisionHandler(.allow)
        }
    }
}


// 키바 주문 비밀번호(숫자 4자리)를 이 기기 키체인에만 둠. 기기 잠금이 풀린 동안만 읽을 수 있고 백업·다른 기기로 옮겨지지 않음.
// 읽는 건 Face ID(또는 기기 암호)를 통과한 뒤에만 (위 auth 처리). 실제 계좌 비밀번호가 아님.
enum OrderPin {
    static let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "kiba.orderpin", kSecAttrAccount as String: "pin"]
    static func save(_ pin: String) {
        guard pin.count == 4, pin.allSatisfy(\.isNumber) else { return }
        SecItemDelete(q as CFDictionary)
        var a = q; a[kSecValueData as String] = Data(pin.utf8); a[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        SecItemAdd(a as CFDictionary, nil)
    }
    static func load() -> String? {
        var a = q; a[kSecReturnData as String] = true; a[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: AnyObject?
        guard SecItemCopyMatching(a as CFDictionary, &out) == errSecSuccess, let d = out as? Data else { return nil }
        return String(data: d, encoding: .utf8)
    }
    static func clear() { SecItemDelete(q as CFDictionary) }
}


// 아이폰 무음 스위치 확인: 공개 API가 없어서, 0.3초짜리 무음 '시스템 사운드'를 재생해 바로 끝나면(0.1초 안) 무음 모드로 본다.
// 시스템 사운드는 녹음 세션과 상관없이 무음 스위치를 따르므로 키바의 마이크 세션을 건드리지 않음. 앱이 켜질 때·돌아올 때·10초마다 확인
enum SilentSwitch {
    static var sid: SystemSoundID = 0
    static func check(_ done: @escaping (Bool) -> Void) {
        if sid == 0 {
            let url = FileManager.default.temporaryDirectory.appendingPathComponent("kiba-silence.wav")
            if !FileManager.default.fileExists(atPath: url.path) { try? wav(0.3).write(to: url) }
            AudioServicesCreateSystemSoundID(url as CFURL, &sid)
        }
        let t0 = Date()
        AudioServicesPlaySystemSoundWithCompletion(sid) {
            let muted = Date().timeIntervalSince(t0) < 0.1
            DispatchQueue.main.async { done(muted) }
        }
    }
    static func wav(_ sec: Double) -> Data {
        let rate = 16000, n = Int(Double(rate) * sec), bytes = n * 2
        var d = Data()
        func u32(_ v: Int) { var x = UInt32(v).littleEndian; d.append(Data(bytes: &x, count: 4)) }
        func u16(_ v: Int) { var x = UInt16(v).littleEndian; d.append(Data(bytes: &x, count: 2)) }
        d.append("RIFF".data(using: .ascii)!); u32(36 + bytes); d.append("WAVEfmt ".data(using: .ascii)!)
        u32(16); u16(1); u16(1); u32(rate); u32(rate * 2); u16(2); u16(16)
        d.append("data".data(using: .ascii)!); u32(bytes); d.append(Data(count: bytes))
        return d
    }
}


// ---------- 시리로 키바 부르기 (앱 9판): "시리야, 키바에게 물어보기" → 시리가 질문을 받아 앱을 열고 키바 대화로 넘김.
// 애플의 진짜 호출어(기기 전용 칩)를 쓰므로 '키바야' 모델이 안 될 때 시연 보험. 주문은 하지 않음 (질문만 전달)
enum SiriAsk {
    static var pending: String?
    static let note = Notification.Name("KibaSiriAsk")
    static func deliver(_ q: String) {
        pending = q
        DispatchQueue.main.async { NotificationCenter.default.post(name: note, object: nil) }
    }
}

@available(iOS 16.0, *)
struct AskKibaIntent: AppIntent {
    static var title: LocalizedStringResource = "키바에게 물어보기"
    static var description = IntentDescription("키바를 열고 질문을 바로 전합니다")
    static var openAppWhenRun: Bool = true
    @Parameter(title: "질문", requestValueDialog: IntentDialog("무엇을 물어볼까요?"))
    var question: String?
    @MainActor
    func perform() async throws -> some IntentResult {
        SiriAsk.deliver(question ?? "")
        return .result()
    }
}

@available(iOS 16.0, *)
struct KibaShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: AskKibaIntent(), phrases: [
            "\(.applicationName)에게 물어보기",
            "\(.applicationName) 열어 줘",
            "\(.applicationName)야",
            "Ask \(.applicationName)"
        ], shortTitle: "키바에게 물어보기", systemImageName: "waveform")
    }
}
