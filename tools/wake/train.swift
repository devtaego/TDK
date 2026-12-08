// '키바야' 호출어 모델 학습 (맥, Xcode 설치 필요): Create ML 소리 분류
//   swift tools/wake/train.swift [자료 폴더=data/wake/set] [저장=data/wake/KibaWake.mlmodel]
// 자료 폴더 안 kibaya·other·background 폴더 이름이 그대로 라벨이 된다. 앱은 'kibaya' 확률만 본다.
// 저장하면 서버 /v1/wake/model 이 바로 내려준다 (앱을 다시 켜면 새 모델을 받음).
import CreateML
import Foundation

let args = CommandLine.arguments
let setDir = URL(fileURLWithPath: args.count > 1 ? args[1] : "data/wake/set", isDirectory: true)
let out = URL(fileURLWithPath: args.count > 2 ? args[2] : "data/wake/KibaWake.mlmodel")

print("학습 자료:", setDir.path)
let t0 = Date()
let params = MLSoundClassifier.ModelParameters(maxIterations: 100)
let model = try MLSoundClassifier(trainingData: .labeledDirectories(at: setDir), parameters: params)
let trainErr = model.trainingMetrics.classificationError
let valErr = model.validationMetrics.classificationError
print(String(format: "학습 정확도 %.1f%% · 검증 정확도 %.1f%% · %.0f초", (1 - trainErr) * 100, (1 - valErr) * 100, Date().timeIntervalSince(t0)))
print("검증 혼동표:\n\(model.validationMetrics.confusion)")
// 학습에 안 쓴 목소리(data/wake/test)로 시험: 처음 듣는 사람 목소리에서 '키바야'를 몇 번 알아듣는지
let testDir = setDir.deletingLastPathComponent().appendingPathComponent("test", isDirectory: true)
if FileManager.default.fileExists(atPath: testDir.appendingPathComponent("kibaya").path) {
    let ev = model.evaluation(on: .labeledDirectories(at: testDir))
    print(String(format: "처음 듣는 목소리 시험 정확도 %.1f%%", (1 - ev.classificationError) * 100))
    print("시험 혼동표:\n\(ev.confusion)")
}
// 키바 자기 목소리(학습에 안 쓴 실제 음성)를 '키바야'로 잘못 보는 비율: 0%가 목표
let kibaDir = setDir.deletingLastPathComponent().appendingPathComponent("test_kiba", isDirectory: true)
if FileManager.default.fileExists(atPath: kibaDir.appendingPathComponent("other").path) {
    let ev = model.evaluation(on: .labeledDirectories(at: kibaDir))
    // 정답은 모두 other. background로 본 건 괜찮고, Predicted가 kibaya인 줄만 '스스로 깸'
    print("키바 목소리 시험 혼동표 (Predicted=kibaya인 개수가 스스로 깨는 경우, 0이 목표):\n\(ev.confusion)")
}
let meta = MLModelMetadata(author: "KIBA", shortDescription: "키바야 호출어 소리 분류 (kibaya/other/background)", version: ISO8601DateFormatter().string(from: Date()))
let tmp = out.deletingLastPathComponent().appendingPathComponent("KibaWake.tmp.mlmodel")
try? FileManager.default.removeItem(at: tmp)
try model.write(to: tmp, metadata: meta)
_ = try? FileManager.default.removeItem(at: out)
try FileManager.default.moveItem(at: tmp, to: out)  // 다 쓴 뒤 한 번에 바꿈 (서버가 반쯤 쓴 파일을 내려주지 않게)
print("저장:", out.path)
