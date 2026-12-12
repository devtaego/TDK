"""Core ML 변환본(CPU)으로 시험 파일을 채점하고 기준값을 고름."""
import sys, numpy as np, coremltools as ct
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_kws import load_dir
D = Path(sys.argv[2] if len(sys.argv) > 2 else "data/wake")
m = ct.models.MLModel(sys.argv[1], compute_units=ct.ComputeUnit.CPU_ONLY)
sc = lambda d: np.array([float(np.ravel(m.predict({"audio": x})["kibaya"])[0]) for x in load_dir(D / d).astype(np.float32) / 32768])
p, n, k = sc("test/kibaya"), sc("test/other"), sc("test_kiba/other")
print(f"files pos {len(p)} neg {len(n)} kiba {len(k)}")
idle = talk = None
for t in np.round(np.arange(0.05, 1.0, 0.05), 2):
    r, fo, fk = (p >= t).mean(), (n >= t).mean(), (k >= t).mean()
    ok = r >= 0.9 and fo <= 0.05 and fk <= 0.05
    print(f"thr {t:.2f} 키바야 {r*100:5.1f}% ({(p>=t).sum()}/{len(p)})  다른말오인 {fo*100:4.1f}% ({(n>=t).sum()})  키바목소리오인 {fk*100:4.1f}% ({(k>=t).sum()})" + ("  ← 기준 통과" if ok else ""))
    if ok and idle is None: idle = float(t)
    if r >= 0.8 and fk == 0 and talk is None: talk = float(t)
print("idle 후보", idle, "talk 후보(키바 오인 0, 키바야 80%↑)", talk)
print("키바 목소리 최고점 상위 5", np.round(np.sort(k)[-5:], 3), "키바야 최저점 하위 5", np.round(np.sort(p)[:5], 3))
