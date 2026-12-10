// 앱 안 받아쓰기: 아이폰 자체 음성 인식(SFSpeechRecognizer, 한국어)으로 마이크를 직접 받아 웹에 실시간 전달한다.
// - 웹(WKWebView) 마이크 + 맥 Whisper 방식은 느리고, 키바 목소리 재생 뒤 마이크 입력이 0이 되는 문제가 있어서 바꿈
// - 말하는 동안 중간 결과(partial)를 보내고, 말이 0.6초 멈추면 최종 결과(final)로 보내고 다음 문장을 바로 이어 들음
// - 소리는 저장하지 않는다. 웹은 window.kibaStt({type, text|state|error})로 받는다
import AVFoundation
import Speech
import UIKit
import WebKit

final class NativeSTT {
    weak var web: WKWebView?
    private let rec = SFSpeechRecognizer(locale: Locale(identifier: "ko-KR"))
    private let engine = AVAudioEngine()
    private var req: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var words: [String] = []
    private var last = ""
    private var alts: [String] = []  // 인식 후보 (웹이 키바가 알아듣는 후보를 고름)
    private var gen = 0
    private var silence: Timer?
    private var on = false
    private var tapped = false
    private var frames = 0       // 마이크 버퍼가 들어오는지 (멈추면 0에서 안 늘어남)
    private var lastFrames = -1
    private var watch: Timer?
    private var errs = 0  // 기기 안 인식이 연달아 실패하면(한국어 모델 없음 등) 애플 서버 인식으로 바꿈
    // 질문을 듣는 동안(웹이 mode srv=true)은 애플 서버 인식: 한국어 종목명이 더 정확하다. '키바야' 대기는 기기 안(빠르고 횟수 제한 없음)
    private var srv = false
    private var srvErrs = 0  // 서버 인식이 연달아 실패하면(네트워크 등) 이번 질문은 기기 안으로
    private var t0 = Date()  // 문장 시작 시각 (기록용)
    // 질문 소리: 16kHz 모노로 바꿔 문장 하나만 메모리에 모았다가, 질문이면 웹에 넘김(웹이 맥 서버 → 일레븐랩스로 받아 적음). 저장하지 않음
    private let outFmt = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!
    private var conv: AVAudioConverter?
    private var pcm = Data()
    private let lock = NSLock()
    // 최근 3초 소리 (앱 13판): '키바야'로 깨기 직전 웹이 달라고 하면 넘겨서 서버가 등록한 목소리인지 확인 (내 목소리에만 반응). 저장하지 않음
    private var recent = Data()
    // '키바야' 전용 모델 (서버에서 받음, 없으면 꺼진 채로) + 설정 › 호출어 녹음 중이면 모든 문장의 소리를 웹에 넘김
    let wake = KibaWake()
    private var recording = false
    // 키바 전용 언어 모델 (iOS 17+, 앱 9판): 서버 /v1/stt/lm의 종목·질문 문장으로 기기 안에서 만들어 기기 안 받아쓰기에 붙임
    private var lmConfig: Any?
    private var lmOn = true
    private var lmWake = true  // 대기 중 받아쓰기에도 전용 언어 모델 (웹 cmd lm의 wake)
    private var slow = false  // 편하게 듣기: 말 끝을 두 배 더 기다림 (중장년, 앱 9판)  // 웹 관리자에서 끄고 켬 (인식 측정 전후 비교)
    private var aec = false  // 에코 제거(voice processing): 키바 목소리를 마이크에서 빼서 말하는 중 "키바야"를 더 잘 들음. 웹 설정으로 켬

    static var state: String {
        switch SFSpeechRecognizer.authorizationStatus() {
        case .authorized: return "granted"
        case .denied, .restricted: return "denied"
        default: return "undetermined"
        }
    }

    init() {
        wake.onScore = { [weak self] c in guard let self, self.on else { return }; self.send(["type": "wake", "conf": c]) }
        wake.onLog = { [weak self] t in self?.send(["type": "log", "text": t]) }
        // 키바 목소리 재생 등으로 오디오 장치 설정이 바뀌면 엔진이 멈추므로 다시 켬
        NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) { [weak self] _ in
            guard let self, self.on else { return }
            self.send(["type": "log", "text": "engine config change"])
            self.restartEngine()
        }
        NotificationCenter.default.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) { [weak self] n in
            guard let self, self.on else { return }
            let r = (n.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt) ?? 0
            self.send(["type": "log", "text": "route change \(r) running=\(self.engine.isRunning)"])
            if !self.engine.isRunning { self.restartEngine() }
        }
        // 안전장치: 키바 목소리를 끊거나 틀 때 웹이 오디오 세션을 바꾸면 엔진이 소리 없이 멈출 수 있음 → 1.5초마다 확인해 다시 켬
        watch = Timer.scheduledTimer(withTimeInterval: 1.5, repeats: true) { [weak self] _ in
            guard let self, self.on else { return }
            if !self.engine.isRunning || self.frames == self.lastFrames {
                self.send(["type": "log", "text": "watchdog restart running=\(self.engine.isRunning) frames=\(self.frames)"])
                self.restartEngine()
            }
            self.lastFrames = self.frames
        }
        NotificationCenter.default.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] n in
            guard let self, self.on, let t = n.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt else { return }
            self.send(["type": "log", "text": "interruption \(t)"])
            if t == AVAudioSession.InterruptionType.ended.rawValue { self.restartEngine() }
        }
    }

    func start(words: [String], keep: Bool = false) {
        // 앱이 화면 뒤에 있을 땐 마이크를 켜지 않음 (잠금 화면에서 웹이 대기를 다시 켜려 해도 무시)
        guard UIApplication.shared.applicationState == .active else {
            send(["type": "state", "state": "idle", "reason": "viewer_stopped"]); return
        }
        self.words = words
        if on {  // 이미 듣는 중이면(끼어들기 직후 등) 새 문장으로 다시 시작, 엔진이 멈춰 있으면 다시 켬
            // keep: 조용할 때 "키바야 삼성 얼마야"처럼 이어 말하는 중이면 지금 문장을 끊지 않음 (질문 앞부분이 잘리지 않게)
            if !engine.isRunning { restartEngine() } else if !(keep && !last.isEmpty) { silence?.invalidate(); newTask() }
            send(["type": "state", "state": "listening"]); return
        }
        switch SFSpeechRecognizer.authorizationStatus() {
        case .notDetermined:
            SFSpeechRecognizer.requestAuthorization { _ in DispatchQueue.main.async { self.start(words: words) } }
            return
        case .authorized: break
        default:
            send(["type": "error", "error": "sr_denied"]); return
        }
        guard Mic.state == "granted" else { send(["type": "error", "error": "not_granted"]); return }
        guard let rec, rec.isAvailable else { send(["type": "error", "error": "unavailable"]); return }
        on = true
        guard restartEngine() else { on = false; send(["type": "error", "error": "mic"]); return }
        send(["type": "state", "state": "listening"])
    }

    // 웹이 듣는 모드를 알려 줌: 질문 듣기(srv=true) / 대기(false). 말하는 중이 아니면 바로 새 작업으로 바꿈
    func mode(srv want: Bool) {
        guard want != srv else { return }
        srv = want; srvErrs = 0
        send(["type": "log", "text": "mode \(want ? "server" : "device")"])
        if on && last.isEmpty { silence?.invalidate(); newTask() }
    }

    // '말하기 끝'으로 웹이 지금 문장을 가져갔으면, 같은 문장이 final로 또 오지 않게 새로 시작
    func echo(_ want: Bool) {
        guard want != aec else { return }
        aec = want
        send(["type": "log", "text": "aec \(want)"])
        if on { restartEngine() }
    }

    func pace(_ s: Bool) { slow = s }

    func lm(_ want: Bool, wake: Bool? = nil) {
        lmOn = want
        if let wake { lmWake = wake }
        send(["type": "lm", "state": lmConfig == nil ? "none" : (want ? "ready" : "off")])
        if on && last.isEmpty { silence?.invalidate(); newTask() }
    }

    func loadLM() {
        if #available(iOS 17.0, *) { Task { await self.buildLM() } } else { send(["type": "lm", "state": "unsupported"]) }
    }

    @available(iOS 17.0, *)
    private func buildLM() async {
        do {
            let base = Config.url
            var rq = URLRequest(url: URL(string: "/v1/stt/lm", relativeTo: base)!.absoluteURL)
            rq.timeoutInterval = 30
            if let tok = URLComponents(url: base, resolvingAgainstBaseURL: false)?.queryItems?.first(where: { $0.name == "token" })?.value {
                rq.setValue("Bearer \(tok)", forHTTPHeaderField: "Authorization")
            }
            let (d, resp) = try await URLSession.shared.data(for: rq)
            guard (resp as? HTTPURLResponse)?.statusCode == 200,
                  let o = try JSONSerialization.jsonObject(with: d) as? [String: Any],
                  let ver = o["version"] as? String, let ps = o["phrases"] as? [[Any]] else {
                send(["type": "lm", "state": "error", "error": "download"]); return
            }
            let dir = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("kiba-lm", isDirectory: true)
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let asset = dir.appendingPathComponent("kiba-\(ver).bin")
            let cfg = SFSpeechLanguageModel.Configuration(languageModel: dir.appendingPathComponent("lm-\(ver)"),
                                                          vocabulary: dir.appendingPathComponent("vocab-\(ver)"))
            let t0 = Date()
            if !FileManager.default.fileExists(atPath: asset.path) {
                let data = SFCustomLanguageModelData(locale: Locale(identifier: "ko_KR"), identifier: "com.kiba.lm", version: ver)
                for p in ps {
                    guard let t = p.first as? String, let c = (p.last as? NSNumber)?.intValue, c > 0 else { continue }
                    data.insert(phraseCount: SFCustomLanguageModelData.PhraseCount(phrase: t, count: c))
                }
                try await data.export(to: asset)
            }
            try await SFSpeechLanguageModel.prepareCustomLanguageModel(for: asset, clientIdentifier: "com.kiba.lm", configuration: cfg)
            let ms = Int(Date().timeIntervalSince(t0) * 1000)
            await MainActor.run {
                self.lmConfig = cfg
                self.send(["type": "lm", "state": self.lmOn ? "ready" : "off", "ver": ver, "n": ps.count, "ms": ms])
                if self.on && self.last.isEmpty { self.newTask() }
            }
        } catch {
            send(["type": "lm", "state": "error", "error": String(describing: error).prefix(160).description])
        }
    }

    func record(_ want: Bool) { recording = want; send(["type": "log", "text": "rec \(want)"]) }

    func reset() { guard on else { return }; silence?.invalidate(); silence = nil; newTask() }

    func stop() {
        guard on else { return }
        on = false
        silence?.invalidate(); silence = nil
        gen += 1
        task?.cancel(); task = nil
        req?.endAudio(); req = nil
        engine.stop()
        if tapped { engine.inputNode.removeTap(onBus: 0); tapped = false }
        wake.stop()
        send(["type": "state", "state": "idle", "reason": "viewer_stopped"])
    }

    @discardableResult
    private func restartEngine() -> Bool {
        engine.stop()
        if tapped { engine.inputNode.removeTap(onBus: 0); tapped = false }
        let s = AVAudioSession.sharedInstance()
        try? s.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetooth, .allowBluetoothA2DP])
        if #available(iOS 13.0, *) { try? s.setAllowHapticsAndSystemSoundsDuringRecording(true) }  // 무음 스위치 판정이 듣는 중에도 맞게 (앱 10판)
        try? s.setActive(true)
        let input = engine.inputNode
        if input.isVoiceProcessingEnabled != aec {
            do { try input.setVoiceProcessingEnabled(aec) } catch { send(["type": "log", "text": "aec fail \(error.localizedDescription)"]) }
        }
        let fmt = input.outputFormat(forBus: 0)
        guard fmt.sampleRate > 0, fmt.channelCount > 0 else { return false }
        conv = AVAudioConverter(from: fmt, to: outFmt)
        wake.setup(format: fmt)
        input.installTap(onBus: 0, bufferSize: 1024, format: fmt) { [weak self] b, _ in self?.req?.append(b); self?.frames &+= 1; self?.capture(b); self?.wake.feed(b) }
        tapped = true
        engine.prepare()
        lastFrames = -1
        do { try engine.start() } catch { send(["type": "log", "text": "engine start fail \(error.localizedDescription)"]); return false }
        newTask()
        return true
    }

    // 문장 하나마다 새 인식 작업: 말이 멈추면 final을 보내고 바로 다음 작업으로 이어 들음
    private func newTask() {
        guard on, let rec else { return }
        gen += 1
        let g = gen
        task?.cancel(); req?.endAudio()
        last = ""
        // 새 문장 앞에 직전 0.5초를 붙여 둠: 인식 작업을 다시 시작하는 틈에 말 앞부분이 잘리지 않게 (녹음 화면에선 붙이지 않음)
        lock.lock(); let tail = recording ? Data() : pcm.suffix(16_000); pcm.removeAll(keepingCapacity: true); pcm.append(tail); lock.unlock()
        let r = SFSpeechAudioBufferRecognitionRequest()
        r.shouldReportPartialResults = true
        r.contextualStrings = words
        let lmReady = lmOn && lmConfig != nil && rec.supportsOnDeviceRecognition
        let useSrv = srv && srvErrs < 2 && !lmReady  // 전용 언어 모델이 있으면 질문도 기기 안에서 (종목 이름을 배운 모델)
        if !useSrv && rec.supportsOnDeviceRecognition && errs < 4 { r.requiresOnDeviceRecognition = true }  // 기기 안에서 처리: 빠르고 1분 제한 없음
        // '키바야' 대기(기기 안)에도 전용 언어 모델을 붙임: 모델 문장에 '키바야'가 가장 큰 가중치로 들어 있어 받아쓰기가 '키바야'로 적을 확률이 오름 (대기 깨우기는 모델 점수+받아쓰기 글자가 같이 맞아야 함)
        let lmWakeReady = !srv && lmWake && lmConfig != nil
        if #available(iOS 17.0, *), lmReady || lmWakeReady, r.requiresOnDeviceRecognition, let c = lmConfig as? SFSpeechLanguageModel.Configuration {
            r.customizedLanguageModel = c
        }
        if useSrv { r.taskHint = .search }  // 짧은 질문 위주
        t0 = Date()
        if #available(iOS 16.0, *) { r.addsPunctuation = false }
        req = r
        task = rec.recognitionTask(with: r) { [weak self] res, err in
            DispatchQueue.main.async {
                guard let self, self.on, g == self.gen else { return }
                if let res {
                    self.errs = 0
                    if useSrv { self.srvErrs = 0 }
                    let t = res.bestTranscription.formattedString
                    if res.isFinal {
                        self.alts = res.transcriptions.prefix(3).map { $0.formattedString }
                        let segs = res.bestTranscription.segments
                        self.conf = segs.isEmpty ? -1 : segs.map { Double($0.confidence) }.reduce(0, +) / Double(segs.count)
                        self.finish(t); return
                    }
                    if t != self.last {
                        self.last = t
                        self.alts = res.transcriptions.prefix(3).map { $0.formattedString }
                        self.send(["type": "partial", "text": t])
                        self.silence?.invalidate()
                        // 질문이 끝난 모양("…얼마야", "…어때", "…알려 줘")이면 0.3초, 아니면 0.6초 조용할 때 문장을 끝냄
                        let done = t.range(of: "(얼마야|얼마예요|얼마지|얼마|어때|어때요|어떄|알려\\s?줘|알려\\s?주세요|해\\s?줘|떨어졌어|떨어졌지|올랐어|내렸어|뭐야|뭐예요|있어|있나|됐어|했어|니|나요|까)\\??$", options: .regularExpression) != nil
                        self.silence = Timer.scheduledTimer(withTimeInterval: (done ? 0.3 : 0.6) * (self.slow ? 2 : 1), repeats: false) { [weak self] _ in
                            guard let self, g == self.gen else { return }
                            self.finish(self.last)
                        }
                    }
                } else if let err {
                    if useSrv { self.srvErrs += 1; if self.srvErrs == 2 { self.send(["type": "log", "text": "server fail, device \((err as NSError).code)"]) } } else { self.errs += 1 }
                    if self.errs == 4 { self.send(["type": "log", "text": "on-device fail, server \((err as NSError).code)"]) }
                    // 말이 없어서 끝난 경우 등: 잠깐 쉬고 다시 들음
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { if self.on && g == self.gen { self.newTask() } }
                }
            }
        }
    }

    private var conf: Double = -1  // 최종 결과의 평균 확신도 (0~1, 모르면 -1)

    private func finish(_ t: String) {
        silence?.invalidate(); silence = nil
        let text = t.trimmingCharacters(in: .whitespaces)
        if !text.isEmpty {
            let ms = Int(Date().timeIntervalSince(t0) * 1000)
            lock.lock(); let audio = pcm; pcm = Data(); lock.unlock()
            var o: [String: Any] = ["type": "final", "text": text, "alts": alts, "srv": srv && srvErrs < 2, "conf": conf, "ms": ms]
            // 질문을 듣는 중이거나 '키바야'로 시작한 문장만, 0.4초 이상일 때 소리를 같이 넘김 (주변 대화는 넘기지 않음)
            if recording && audio.count >= 9_600 { o["wav"] = NativeSTT.wav(audio).base64EncodedString(); o["rec"] = true }
            else if audio.count >= 12_800 && (srv || text.range(of: "[키기치]\\s?바", options: .regularExpression) != nil) {
                o["wav"] = NativeSTT.wav(audio).base64EncodedString()
            }
            send(o)
        }
        alts = []; conf = -1
        newTask()
    }

    // 마이크 버퍼 → 16kHz 모노 16비트, 최대 15초
    private func capture(_ b: AVAudioPCMBuffer) {
        guard let conv else { return }
        let cap = AVAudioFrameCount(Double(b.frameLength) * 16000 / b.format.sampleRate) + 64
        guard let out = AVAudioPCMBuffer(pcmFormat: outFmt, frameCapacity: cap) else { return }
        var fed = false
        var err: NSError?
        conv.convert(to: out, error: &err) { _, st in
            if fed { st.pointee = .noDataNow; return nil }
            fed = true; st.pointee = .haveData; return b
        }
        guard err == nil, out.frameLength > 0, let p = out.int16ChannelData else { return }
        let d = Data(bytes: p[0], count: Int(out.frameLength) * 2)
        lock.lock(); if pcm.count < 480_000 { pcm.append(d) }
        recent.append(d); if recent.count > 96_000 { recent.removeFirst(recent.count - 96_000) }
        lock.unlock()
    }

    // 웹 cmd clip: 최근 1.5~3초 소리를 WAV(base64)로 넘김 (화자 확인용, 앱 13판)
    func clip(id: String, sec: Double) {
        let n = max(16_000, min(96_000, Int(sec * 32_000) / 2 * 2))
        lock.lock(); let d = recent.suffix(n); lock.unlock()
        send(["type": "clip", "id": id, "wav": Self.wav(Data(d)).base64EncodedString()])
    }

    static func wav(_ d: Data) -> Data {
        var h = Data()
        func u32(_ v: UInt32) { withUnsafeBytes(of: v.littleEndian) { h.append(contentsOf: $0) } }
        func u16(_ v: UInt16) { withUnsafeBytes(of: v.littleEndian) { h.append(contentsOf: $0) } }
        h.append(contentsOf: Array("RIFF".utf8)); u32(UInt32(36 + d.count)); h.append(contentsOf: Array("WAVE".utf8))
        h.append(contentsOf: Array("fmt ".utf8)); u32(16); u16(1); u16(1); u32(16000); u32(32000); u16(2); u16(16)
        h.append(contentsOf: Array("data".utf8)); u32(UInt32(d.count))
        return h + d
    }

    private func send(_ o: [String: Any]) {
        guard let d = try? JSONSerialization.data(withJSONObject: o), let j = String(data: d, encoding: .utf8) else { return }
        DispatchQueue.main.async { self.web?.evaluateJavaScript("window.kibaStt && window.kibaStt(\(j))", completionHandler: nil) }
    }
}
