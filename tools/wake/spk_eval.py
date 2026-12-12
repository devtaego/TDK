"""내 목소리에만 반응: 기준값 정하기 (맥에서, 서버 끄지 않아도 됨).

  ~/kws-venv/bin/python tools/wake/spk_eval.py                 # 결과만 보기
  ~/kws-venv/bin/python tools/wake/spk_eval.py --write         # data/wake/spk.json 에 기준값 저장 (서버가 바로 읽음)
  --other 폴더 여러 개: 다른 사람 '키바야' (기본: data/wake/test/kibaya 합성 목소리 + data/wake/rec/team* 있으면)

본인: data/wake/rec/owner/*.wav. 한 개씩 빼고 나머지 평균과 비교(leave-one-out) → 실제 쓸 때와 같은 조건.
기준값 = 본인 통과율이 --keep(기본 95%) 이상인 가장 높은 값. 다른 목소리 통과율도 같이 보여 줌.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spk_worker as W  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
WAKE = ROOT / "data" / "wake"


def embs(emb, files):
    out = []
    for f in files:
        x = W.read_wav(f.read_bytes())
        if x is not None and len(x) >= 4000:
            out.append(np.array(emb(x)))
    return np.array(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", default=str(WAKE / "rec" / "owner"))
    ap.add_argument("--other", nargs="*", default=None)
    ap.add_argument("--keep", type=float, default=0.95, help="본인 통과율 목표")
    ap.add_argument("--max-other", type=int, default=300, help="다른 목소리 폴더당 최대 파일 수")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    own_files = sorted(Path(a.owner).glob("*.wav"))
    if len(own_files) < 5:
        sys.exit(f"본인 녹음이 {len(own_files)}개뿐: 앱 설정 › '키바야' 목소리 녹음 › 내 목소리 등록하기(10번) 먼저")
    others = a.other if a.other is not None else [str(WAKE / "test" / "kibaya")] + [str(p) for p in sorted((WAKE / "rec").glob("team*"))]
    emb = W.load()
    E = embs(emb, own_files)
    n = len(E)
    own = []
    for i in range(n):
        c = np.delete(E, i, axis=0).mean(axis=0)
        c /= np.linalg.norm(c) + 1e-9
        own.append(float(E[i] @ c))
    own = np.array(own)
    cen = E.mean(axis=0)
    cen /= np.linalg.norm(cen) + 1e-9
    oth = {}
    for d in others:
        fs = sorted(Path(d).glob("*.wav"))[: a.max_other]
        if fs:
            O = embs(emb, fs)
            if len(O):
                oth[d] = O @ cen
    thr = float(np.quantile(own, 1 - a.keep))
    thr = max(0.15, min(0.8, round(thr - 0.02, 2)))  # 조금 여유 (시연 날 목소리·거리 차이)
    print(f"본인 {n}개: 최소 {own.min():.2f} · 중앙 {np.median(own):.2f} · 최대 {own.max():.2f}")
    for d, s in oth.items():
        print(f"다른 목소리 {Path(d).relative_to(ROOT) if Path(d).is_relative_to(ROOT) else d} {len(s)}개: 중앙 {np.median(s):.2f} · 최대 {s.max():.2f} · 기준 {thr:.2f}에서 통과 {np.mean(s >= thr) * 100:.1f}%")
    print(f"기준값 {thr:.2f}: 본인 통과 {np.mean(own >= thr) * 100:.0f}%")
    for t in (0.2, 0.25, 0.3, 0.35, 0.4, 0.5):
        fa = " · ".join(f"{np.mean(s >= t) * 100:.0f}%" for s in oth.values()) or "-"
        print(f"  {t:.2f}: 본인 {np.mean(own >= t) * 100:.0f}% / 다른 목소리 {fa}")
    if a.write:
        p = WAKE / "spk.json"
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            j = {}
        j.update(thr=thr, on=j.get("on", True), owner_n=n)
        p.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
        print(f"저장: {p} {j}")


if __name__ == "__main__":
    main()
