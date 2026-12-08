"""학습한 .pt를 앱용 .mlmodel(neuralnetwork, 입력 audio[16000] → kibaya)로 내보내고, 시험 파일 점수가 PyTorch와 같은지 확인."""
import sys, numpy as np, torch, torch.nn as nn, torch.nn.functional as F, coremltools as ct
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_kws import KWS, N, load_dir
pt, out = sys.argv[1], sys.argv[2]
data = Path(sys.argv[3] if len(sys.argv) > 3 else "data/wake")
m = KWS(); m.load_state_dict(torch.load(pt, map_location="cpu")); m.eval()
class Export(nn.Module):
    def __init__(s, m): super().__init__(); s.m = m
    def forward(s, audio): return F.softmax(s.m(audio.reshape(1, N)), 1)[:, 0]
ex = torch.jit.trace(Export(m), torch.zeros(N))
ml = ct.convert(ex, inputs=[ct.TensorType(name="audio", shape=(N,))], outputs=[ct.TensorType(name="kibaya")],
                convert_to="neuralnetwork", minimum_deployment_target=ct.target.iOS14)
ml.short_description = "키바야 호출어 (로그멜+CNN, 16kHz 1초, 출력 kibaya 확률)"
ml.save(out)
print("저장", out)
ml2 = ct.models.MLModel(out, compute_units=ct.ComputeUnit.ALL)  # 폰처럼 뉴럴엔진(fp16) 포함
for name, d in [("pos", "test/kibaya"), ("neg", "test/other"), ("kiba", "test_kiba/other")]:
    X = load_dir(data / d)[:20].astype(np.float32) / 32768
    with torch.no_grad(): tp = F.softmax(m(torch.from_numpy(X)), 1)[:, 0].numpy()
    cp = np.array([float(np.ravel(ml2.predict({"audio": x})["kibaya"])[0]) for x in X])
    print(name, "최대 차이", float(np.abs(tp - cp).max()), "torch", np.round(tp[:5], 3), "coreml", np.round(cp[:5], 3))
