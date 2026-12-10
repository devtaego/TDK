"""내 목소리에만 반응: 화자 임베딩 작업자 (서버 app/spk.py가 상주 하위 프로세스로 띄움).

speechbrain ECAPA(spkrec-ecapa-voxceleb, 192차원)로 16kHz WAV의 목소리 특징을 뽑는다.
stdin으로 JSON 한 줄을 받고 stdout으로 JSON 한 줄을 돌려준다. 소리는 저장하지 않는다.
  {"id": 1, "wav_b64": "..."}        → {"id": 1, "emb": [192개]}
  {"id": 2, "paths": ["a.wav", ...]} → {"id": 2, "embs": [[...], ...]}   (등록용, 읽지 못한 파일은 null)
처음 한 줄은 {"ready": true} 또는 {"ready": false, "error": "..."}.

설치 (맥, 한 번): ~/kws-venv/bin/pip install speechbrain   (torch·torchaudio는 kws-venv에 맞는 것 그대로)
모델은 처음 켤 때 허깅페이스에서 받아 data/wake/cache/spkrec 에 둔다 (약 80MB).
"""
from __future__ import annotations

import base64
import io
import json
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def read_wav(data: bytes) -> np.ndarray | None:
    try:
        with wave.open(io.BytesIO(data)) as w:
            if w.getsampwidth() != 2:
                return None
            sr, ch, raw = w.getframerate(), w.getnchannels(), w.readframes(w.getnframes())
    except Exception:
        return None
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != 16000 and len(x):
        n = int(len(x) * 16000 / sr)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    return x


def voiced(x: np.ndarray) -> np.ndarray:
    """말소리 구간만: 20ms 창 중 가장 큰 창의 -26dB 이상인 창 (앞뒤 0.1초 여유). 0.4초보다 짧으면 원래 소리."""
    f = 320
    n = len(x) // f
    if n < 5:
        return x
    rms = np.sqrt((x[: n * f].reshape(n, f) ** 2).mean(axis=1) + 1e-10)
    keep = rms >= rms.max() * 0.05
    keep = np.convolve(keep.astype(float), np.ones(11), "same") > 0
    y = x[: n * f].reshape(n, f)[keep].reshape(-1)
    return y if len(y) >= 6400 else x


def load():
    """ECAPA 인코더를 올리고 emb(x) 함수를 돌려줌 (spk_eval.py도 씀)."""
    import torch
    try:
        from speechbrain.inference.speaker import EncoderClassifier
    except ImportError:  # speechbrain 0.5
        from speechbrain.pretrained import EncoderClassifier
    torch.set_num_threads(2)
    enc = EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb",
                                         savedir=str(ROOT / "data" / "wake" / "cache" / "spkrec"),
                                         run_opts={"device": "cpu"})
    enc.eval()

    def emb(x: np.ndarray) -> list[float]:
        with torch.no_grad():
            e = enc.encode_batch(torch.from_numpy(np.ascontiguousarray(voiced(x))).unsqueeze(0)).reshape(-1)
        e = e / (e.norm() + 1e-9)
        return [round(float(v), 5) for v in e]
    return emb


def main() -> None:
    import contextlib
    try:
        with contextlib.redirect_stdout(sys.stderr):  # 라이브러리가 stdout에 뭘 찍어도 JSON 줄이 깨지지 않게
            emb = load()
            emb(np.zeros(16000, dtype=np.float32))  # 처음 한 번 데워 두기
    except Exception as e:  # 설치 안 됨·모델 못 받음 → 서버는 확인 없이 깨움(fail-open)
        print(json.dumps({"ready": False, "error": f"{type(e).__name__}: {e}"[:300]}), flush=True)
        return

    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except Exception:
            continue
        out: dict = {"id": req.get("id")}
        try:
            if "paths" in req:
                embs = []
                for p in req["paths"]:
                    x = read_wav(Path(p).read_bytes()) if Path(p).is_file() else None
                    embs.append(emb(x) if x is not None and len(x) >= 4000 else None)
                out["embs"] = embs
            else:
                x = read_wav(base64.b64decode(req.get("wav_b64", "")))
                out["emb"] = emb(x) if x is not None and len(x) >= 4000 else None
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"[:200]
        sys.__stdout__.write(json.dumps(out) + "\n")
        sys.__stdout__.flush()


if __name__ == "__main__":
    main()
