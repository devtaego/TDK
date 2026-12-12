// '키바야' 전용 호출어 귀: 맥에서 학습한 소리 분류 모델(Create ML, tools/wake)을 서버에서 받아 기기 안에서 돌린다.
// - 받아쓰기(SFSpeech)와 같은 마이크 버퍼를 0.25초 간격으로 보고, '키바야' 확률을 웹에 알린다 (웹이 기준값을 정함)
// - 서버에 모델이 없거나(학습 전) 받기·불러오기에 실패하면 아무것도 하지 않는다 → 지금의 받아쓰기 방식으로만 '키바야'를 찾음
// - 소리는 저장하지 않는다
// - 모델은 두 종류를 받는다 (앱 6판부터):
//   1) Create ML 소리 분류기 → SoundAnalysis로
//   2) 직접 만든 호출어 모델(로그멜+CNN 등, coremltools neuralnetwork .mlmodel): 입력 "audio" float32 [16000] 또는 [1,16000] (16kHz 1초),
//      출력 "kibaya"(확률 하나) 또는 클래스 확률 배열(메타데이터 kibaya_index, 없으면 0). 1초 링버퍼를 0.25초마다 돌림
import AVFoundation
import CoreML
import SoundAnalysis

final class KibaWake: NSObject, SNResultsObserving {
    var onScore: ((Double) -> Void)?
    var onLog: ((String) -> Void)?
    private(set) var ready = false
    private var classify: SNClassifySoundRequest?
    private var analyzer: SNAudioStreamAnalyzer?
    private let q = DispatchQueue(label: "kiba.wake")
    private var pos: AVAudioFramePosition = 0
    private var loading = false
    private let target = "kibaya"
    private var fmt: AVAudioFormat?
    // 직접 만든 모델(2번) 경로
    private var raw: MLModel?
    private var rawIn = "audio", rawShape: [NSNumber] = [16000], rawIdx = 0
    private var conv: AVAudioConverter?
    private let out16 = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false)!
    private var ring = [Float](repeating: 0, count: 16000)
    private var since = 0

    // 서버 /v1/wake/model 에서 모델을 받아 컴파일 (앱이 켜질 때 한 번, 웹이 다시 받으라고 하면 또)
    func load() {
        guard !loading else { return }
        loading = true
        let base = (Bundle.main.object(forInfoDictionaryKey: "KIBABaseURL") as? String) ?? ""
        let token = (Bundle.main.object(forInfoDictionaryKey: "KIBAToken") as? String) ?? ""
        guard let root = URL(string: base.isEmpty ? "https://node.taila69fc5.ts.net/app/voice/" : base),
              let url = URL(string: "/v1/wake/model", relativeTo: root) else { loading = false; return }
        var r = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20)
        if !token.isEmpty, !token.hasPrefix("$(") { r.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        URLSession.shared.downloadTask(with: r) { [weak self] file, resp, err in
            guard let self else { return }
            defer { self.loading = false }
            let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
            guard let file, code == 200 else { self.log("wake model none \(code)"); return }
            do {
                let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("KibaWake.mlmodel")
                try? FileManager.default.removeItem(at: tmp)
                try FileManager.default.moveItem(at: file, to: tmp)
                let compiled = try MLModel.compileModel(at: tmp)
                let cfg = MLModelConfiguration(); cfg.computeUnits = .cpuAndGPU  // 뉴럴엔진(fp16)에선 직접 만든 모델 점수가 0이 되는 경우가 있었음 (맥 시험). 1초 창 0.25초마다라 CPU·GPU로 충분
                // 백그라운드로 가는 순간엔 GPU를 못 써서 실행 계획 만들기가 실패함(12/9 7번) → CPU만으로 다시 (앱 12판)
                let model: MLModel
                do { model = try MLModel(contentsOf: compiled, configuration: cfg) } catch {
                    let c2 = MLModelConfiguration(); c2.computeUnits = .cpuOnly
                    model = try MLModel(contentsOf: compiled, configuration: c2)
                }
                let ver = (resp as? HTTPURLResponse)?.value(forHTTPHeaderField: "X-Wake-Ver") ?? "-"
                if let (name, shape) = Self.rawInput(model) {  // 직접 만든 호출어 모델
                    let ud = model.modelDescription.metadata[.creatorDefinedKey] as? [String: String]
                    DispatchQueue.main.async {
                        self.raw = model; self.rawIn = name; self.rawShape = shape; self.rawIdx = Int(ud?["kibaya_index"] ?? "") ?? 0
                        self.classify = nil; self.ready = true
                        if let f = self.fmt { self.setup(format: f) }
                        self.log("wake model ok raw v=\(ver) in=\(name)\(shape)")
                    }
                    return
                }
                let req = try SNClassifySoundRequest(mlModel: model)
                req.overlapFactor = 0.75  // 창(약 1초)을 0.25초씩 밀며 봄 → 말 끝나고 빨리 알아챔
                DispatchQueue.main.async {
                    self.classify = req; self.raw = nil
                    self.ready = true
                    if let f = self.fmt { self.setup(format: f) }
                    self.log("wake model ok v=\(ver) labels=\(req.knownClassifications.joined(separator: ","))")
                }
            } catch {
                self.log("wake model fail \(error.localizedDescription)")
            }
        }.resume()
    }

    // 마이크 엔진을 (다시) 켤 때마다: 입력 형식에 맞춰 분석기를 새로 만든다
    func setup(format: AVAudioFormat) {
        fmt = format
        if raw != nil {
            conv = AVAudioConverter(from: format, to: out16)
            q.async { self.ring = [Float](repeating: 0, count: 16000); self.since = 0 }
            return
        }
        guard let classify else { return }
        let a = SNAudioStreamAnalyzer(format: format)
        do { try a.add(classify, withObserver: self) } catch { log("wake add fail \(error.localizedDescription)"); return }
        let old = analyzer
        analyzer = a
        q.async { old?.completeAnalysis() }
        pos = 0
    }

    func stop() { let a = analyzer; analyzer = nil; q.async { a?.completeAnalysis() } }

    // 마이크 버퍼 (오디오 스레드에서 불림): 분석은 별도 줄에서
    func feed(_ b: AVAudioPCMBuffer) {
        if raw != nil { feedRaw(b); return }
        guard let a = analyzer else { return }
        let p = pos
        pos += AVAudioFramePosition(b.frameLength)
        q.async { a.analyze(b, atAudioFramePosition: p) }
    }

    func request(_ request: SNRequest, didProduce result: SNResult) {
        guard let r = result as? SNClassificationResult else { return }
        let c = r.classifications.first { $0.identifier == target }?.confidence ?? 0
        guard c >= 0.5 else { return }  // 0.5 넘는 창만 알림 (기준값·중복 거르기는 웹이: 한 번 부른 말이 여러 창에 걸쳐 잡힘)
        DispatchQueue.main.async { self.onScore?(c) }
    }

    // 입력이 소리 배열 하나([16000] 또는 [1,16000])인 모델이면 직접 만든 호출어 모델로 봄
    private static func rawInput(_ m: MLModel) -> (String, [NSNumber])? {
        let ins = m.modelDescription.inputDescriptionsByName
        guard ins.count == 1, let (name, d) = ins.first, d.type == .multiArray, let c = d.multiArrayConstraint else { return nil }
        let n = c.shape.reduce(1) { $0 * $1.intValue }
        return n == 16000 ? (name, c.shape) : nil
    }

    private func feedRaw(_ b: AVAudioPCMBuffer) {
        guard let conv, let model = raw else { return }
        let cap = AVAudioFrameCount(Double(b.frameLength) * 16000 / b.format.sampleRate) + 32
        guard let o = AVAudioPCMBuffer(pcmFormat: out16, frameCapacity: cap) else { return }
        var used = false
        var err: NSError?
        conv.convert(to: o, error: &err) { _, st in
            if used { st.pointee = .noDataNow; return nil }
            used = true; st.pointee = .haveData; return b
        }
        guard err == nil, let ch = o.floatChannelData, o.frameLength > 0 else { return }
        let xs = Array(UnsafeBufferPointer(start: ch[0], count: Int(o.frameLength)))
        q.async {
            self.ring.append(contentsOf: xs); if self.ring.count > 16000 { self.ring.removeFirst(self.ring.count - 16000) }
            self.since += xs.count
            guard self.since >= 4000 else { return }  // 0.25초마다
            self.since = 0
            guard let arr = try? MLMultiArray(shape: self.rawShape, dataType: .float32) else { return }
            let p = arr.dataPointer.bindMemory(to: Float.self, capacity: 16000)
            self.ring.withUnsafeBufferPointer { src in p.update(from: src.baseAddress!, count: 16000) }
            guard let fp = try? MLDictionaryFeatureProvider(dictionary: [self.rawIn: arr]),
                  let r = try? model.prediction(from: fp) else { return }
            var c = 0.0
            if let v = r.featureValue(for: "kibaya") {
                c = v.type == .double ? v.doubleValue : (v.multiArrayValue.map { $0[0].doubleValue } ?? 0)
            } else if let n = r.featureNames.first(where: { r.featureValue(for: $0)?.type == .multiArray }), let a = r.featureValue(for: n)?.multiArrayValue, a.count > self.rawIdx {
                c = a[self.rawIdx].doubleValue
            } else if let n = r.featureNames.first(where: { r.featureValue(for: $0)?.type == .dictionary }), let d = r.featureValue(for: n)?.dictionaryValue {
                c = (d[self.target as NSString] as? NSNumber)?.doubleValue ?? 0
            }
            guard c >= 0.5 else { return }
            DispatchQueue.main.async { self.onScore?(c) }
        }
    }

    func request(_ request: SNRequest, didFailWithError error: Error) { log("wake err \(error.localizedDescription)") }

    private func log(_ t: String) { DispatchQueue.main.async { self.onLog?(t) } }
}
