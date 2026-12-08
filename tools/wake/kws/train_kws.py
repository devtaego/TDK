"""'키바야' 발음 전용 호출어 모델 (로그멜 + 작은 CNN) 실험.
data/wake/set (학습), data/wake/test (처음 듣는 목소리), data/wake/test_kiba (키바 자기 목소리)를 그대로 씀.
    (저장소 맨 위에서) venv/bin/python tools/wake/kws/train_kws.py --data data/wake --out kws.mlmodel
입력: 16kHz 1초 float32 [16000] "audio", 출력: "kibaya" 확률 하나 (neuralnetwork .mlmodel). 내보내기·채점은 export_kws.py·eval_cm.py.
"""
import argparse, math, random, time, wave
from pathlib import Path
import numpy as np
import torch, torch.nn as nn, torch.nn.functional as F

SR, N = 16000, 16000
WIN, HOP, NMEL = 400, 160, 40


def load_dir(d):
    xs = []
    for f in sorted(Path(d).glob("*.wav")):
        with wave.open(str(f)) as w:
            a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        a = a[:N] if len(a) >= N else np.pad(a, (0, N - len(a)))
        xs.append(a)
    return np.stack(xs) if xs else np.zeros((0, N), np.int16)


def mel_fb(n_fft=WIN, n_mel=NMEL, fmin=60, fmax=7600):
    hz2m = lambda h: 2595 * np.log10(1 + h / 700)
    m2hz = lambda m: 700 * (10 ** (m / 2595) - 1)
    pts = m2hz(np.linspace(hz2m(fmin), hz2m(fmax), n_mel + 2))
    bins = np.floor((n_fft + 1) * pts / SR).astype(int)
    nb = n_fft // 2 + 1
    fb = np.zeros((n_mel, nb), np.float32)
    for i in range(n_mel):
        l, c, r = bins[i], bins[i + 1], bins[i + 2]
        for k in range(l, c):
            fb[i, k] = (k - l) / max(1, c - l)
        for k in range(c, r):
            fb[i, k] = (r - k) / max(1, r - c)
    return fb


class Frontend(nn.Module):
    """STFT를 conv1d(고정 DFT 가중치)로 계산 → 파워 → 멜 → log. Core ML 변환이 쉬움."""
    def __init__(self):
        super().__init__()
        nb = WIN // 2 + 1
        n = np.arange(WIN); k = np.arange(nb)[:, None]
        win = np.hanning(WIN).astype(np.float32)
        cos = (np.cos(2 * np.pi * k * n / WIN) * win).astype(np.float32)
        sin = (-np.sin(2 * np.pi * k * n / WIN) * win).astype(np.float32)
        self.register_buffer("w", torch.from_numpy(np.concatenate([cos, sin])[:, None, :]))
        self.register_buffer("fb", torch.from_numpy(mel_fb()))
        self.nb = nb

    def forward(self, x):  # x: (B, 16000) float, -1..1
        # 아이폰 뉴럴엔진은 fp16: 제곱값이 넘치지 않게 1/32로 줄이고, 바닥값(1e-4)도 fp16에서 0이 안 되게
        x = (x - x.mean(dim=1, keepdim=True)) * (1.0 / 32)
        s = F.conv1d(x.unsqueeze(1), self.w, stride=HOP)  # (B, 2nb, T)
        p = s[:, :self.nb] ** 2 + s[:, self.nb:] ** 2
        m = torch.matmul(self.fb, p)  # (B, NMEL, T)
        m = torch.log(m + 1e-4)
        # 발화마다 평균을 빼서 음량·마이크 차이를 줄임
        m = m - m.mean(dim=(1, 2), keepdim=True)
        return m.unsqueeze(1)  # (B,1,NMEL,T)


def block(i, o):
    return nn.Sequential(nn.Conv2d(i, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.ReLU(),
                         nn.Conv2d(o, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.ReLU())


class KWS(nn.Module):
    def __init__(self, ncls=2):
        super().__init__()
        self.fe = Frontend()
        self.net = nn.Sequential(block(1, 24), nn.MaxPool2d(2), block(24, 48), nn.MaxPool2d(2),
                                 block(48, 96), nn.MaxPool2d(2), block(96, 128))
        self.drop = nn.Dropout(0.3)
        self.fc = nn.Linear(128, ncls)

    def forward(self, x, spec_aug=False):
        m = self.fe(x)
        if spec_aug:
            B, _, Fm, T = m.shape
            f0 = torch.randint(0, Fm - 6, (B, 1), device=m.device); fw = torch.randint(0, 7, (B, 1), device=m.device)
            t0 = torch.randint(0, T - 12, (B, 1), device=m.device); tw = torch.randint(0, 13, (B, 1), device=m.device)
            fr = torch.arange(Fm, device=m.device)[None]; tr = torch.arange(T, device=m.device)[None]
            fm = ((fr >= f0) & (fr < f0 + fw)).float()[:, None, :, None]; tm = ((tr >= t0) & (tr < t0 + tw)).float()[:, None, None, :]
            m = m * (1 - fm) * (1 - tm)
        h = self.net(m).mean(dim=(2, 3))
        return self.fc(self.drop(h))


def augment(x, bg):
    """x: (B,N) float. 시간 이동·음량·배경 소음 섞기."""
    B = x.shape[0]
    out = np.zeros_like(x)
    for i in range(B):
        s = random.randint(-1600, 1600)  # ±0.1초
        out[i] = np.roll(x[i], s)
        if s > 0: out[i, :s] = 0
        elif s < 0: out[i, s:] = 0
        out[i] *= 10 ** (random.uniform(-12, 6) / 20)
        if len(bg) and random.random() < 0.6:
            n = bg[random.randrange(len(bg))]
            ps, pn = (out[i] ** 2).mean() + 1e-9, (n ** 2).mean() + 1e-9
            snr = random.uniform(0, 20)
            out[i] += n * math.sqrt(ps / (pn * 10 ** (snr / 10)))
        if random.random() < 0.3:
            out[i] += np.random.randn(N).astype(np.float32) * random.uniform(0.001, 0.01)
    return np.clip(out, -1, 1)


def probs(model, X, dev, bs=256):
    model.eval(); ps = []
    with torch.no_grad():
        for i in range(0, len(X), bs):
            x = torch.from_numpy(X[i:i + bs].astype(np.float32) / 32768).to(dev)
            ps.append(F.softmax(model(x), 1)[:, 0].cpu().numpy())
    return np.concatenate(ps) if ps else np.zeros(0)


def report(model, sets, dev, tag=""):
    p = {k: probs(model, v, dev) for k, v in sets.items()}
    print(f"-- {tag}")
    best = None
    for t in [0.5, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99]:
        r = (p["pos"] >= t).mean(); fo = (p["neg"] >= t).mean(); fk = (p["kiba"] >= t).mean()
        print(f"thr {t:.2f}  키바야 {r*100:5.1f}%  다른말오인 {fo*100:5.1f}%  키바목소리오인 {fk*100:5.1f}%")
        if r >= 0.9 and fk <= 0.05 and best is None: best = t
    return best, p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/wake")
    ap.add_argument("--out", default="kws.mlmodel")
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)
    D = Path(a.data)
    t0 = time.time()
    pos = load_dir(D / "set/kibaya"); neg = load_dir(D / "set/other"); bgr = load_dir(D / "set/background")
    test = {"pos": load_dir(D / "test/kibaya"), "neg": load_dir(D / "test/other"), "kiba": load_dir(D / "test_kiba/other")}
    print(f"자료 kibaya {len(pos)} other {len(neg)} background {len(bgr)} · 시험 {[(k, len(v)) for k, v in test.items()]} · {time.time()-t0:.0f}s")
    X = np.concatenate([pos, neg, bgr]); Y = np.concatenate([np.zeros(len(pos)), np.ones(len(neg) + len(bgr))]).astype(np.int64)
    bgf = bgr.astype(np.float32) / 32768
    # 검증: 학습 자료 10%를 무작위로 떼어 둠 (처음 듣는 목소리는 test로 따로 봄)
    idx = np.random.permutation(len(X)); nv = len(X) // 10
    vi, ti = idx[:nv], idx[nv:]
    dev = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    model = KWS().to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=1e-3)
    steps = a.epochs * math.ceil(len(ti) / 128)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=3e-3, total_steps=steps)
    # 다른 말을 키바야로 보는 실수를 더 크게 벌함
    wt = torch.tensor([1.0, 1.5], device=dev)
    for ep in range(a.epochs):
        model.train(); np.random.shuffle(ti); tl = 0; nb = 0
        for i in range(0, len(ti), 128):
            b = ti[i:i + 128]
            xb = augment(X[b].astype(np.float32) / 32768, bgf)
            xt = torch.from_numpy(xb).to(dev); yt = torch.from_numpy(Y[b]).to(dev)
            loss = F.cross_entropy(model(xt, spec_aug=True), yt, weight=wt, label_smoothing=0.05)
            opt.zero_grad(); loss.backward(); opt.step(); sched.step()
            tl += loss.item(); nb += 1
        pv = probs(model, X[vi], dev); acc = ((pv >= 0.5) == (Y[vi] == 0)).mean()
        print(f"epoch {ep+1}/{a.epochs} loss {tl/nb:.3f} 검증 {acc*100:.1f}% · {time.time()-t0:.0f}s", flush=True)
    best, p = report(model, test, dev, "처음 듣는 목소리·키바 목소리 시험")
    torch.save(model.state_dict(), Path(a.out).with_suffix(".pt"))
    # Core ML 변환 (입력 [16000] float32 샘플 → kibaya/other)
    import coremltools as ct
    model = model.cpu().eval()

    class Export(nn.Module):
        def __init__(s, m): super().__init__(); s.m = m
        def forward(s, audio): return F.softmax(s.m(audio.reshape(1, N)), 1)[:, 0]
    ex = torch.jit.trace(Export(model), torch.zeros(N))
    # 앱(KibaWake.swift 6판) 약속: 입력 "audio" float32 [16000], 출력 "kibaya" 확률 하나, neuralnetwork .mlmodel 한 파일
    ml = ct.convert(ex, inputs=[ct.TensorType(name="audio", shape=(N,))], outputs=[ct.TensorType(name="kibaya")],
                    convert_to="neuralnetwork", minimum_deployment_target=ct.target.iOS14)  # 주의: 여기선 train 모드일 수 있어 export_kws.py로 다시 내보내기
    ml.short_description = "키바야 호출어 (로그멜+CNN, 16kHz 1초)"
    ml.save(a.out)
    print("저장", a.out, "· 기준 통과 임계값:", best)


if __name__ == "__main__":
    main()
