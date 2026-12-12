"""실제 목소리 인식률 측정 (설정 › 관리자 › 음성 인식 측정).

정해진 문장을 사람이 읽으면 앱이 받아쓴 결과(아이폰 후보, 일레븐랩스, 최종)를 서버에 남긴다. 소리는 저장하지 않는다.
요약: 받아쓰기 엔진별 글자 오류율(CER), 문장 그대로 맞힌 비율, 종목을 맞게 찾은 비율.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "data" / "asr_eval.jsonl"

SENTENCES = [
    "삼성전자 지금 얼마야", "하이닉스 왜 떨어졌어", "삼전 뉴스 있어", "하닉 공시 알려줘",
    "에코프로비엠 왜 올랐어", "두산에너빌리티 얼마야", "한미사이언스 어때", "알테오젠 뉴스 알려줘",
    "SK바이오팜 얼마야", "LG에너지솔루션 왜 떨어졌어", "삼성바이오로직스 공시 있어", "콘텐트리중앙 얼마야",
    "포스코홀딩스 어때", "카카오 외국인 수급 어때", "엔비디아 얼마야", "테슬라 왜 올랐어",
    "내 계좌 어때", "오늘 얼마 벌었어", "코스피 어때", "환율 얼마야",
    "삼성전자 열 주 사 줘", "현대차 차트 보여줘", "키움증권 왜 떨어졌어", "이번 주 일정 알려줘",
]


def _norm(s: str) -> str:
    return "".join((s or "").split()).lower().rstrip("?.!")


def cer(ref: str, hyp: str) -> float:
    a, b = _norm(ref), _norm(hyp)
    if not a:
        return 0.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return prev[-1] / len(a)


def record(row: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    keep = {k: row.get(k) for k in ("ref", "apple", "alts", "eleven", "final", "lm", "run", "device")}
    keep["t"] = int(time.time())
    with FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(keep, ensure_ascii=False) + "\n")


def rows(run: str | None = None) -> list[dict]:
    if not FILE.is_file():
        return []
    out = []
    for line in FILE.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if run is None or r.get("run") == run:
            out.append(r)
    return out


def summary(run: str | None = None) -> dict:
    from .chat import pick_text
    from .stt_pick import choose
    rs = rows(run)
    srcs: dict[str, list[tuple[str, str]]] = {"apple": [], "eleven": [], "final": [], "pick": []}
    for r in rs:
        ref = r.get("ref") or ""
        if r.get("apple"):
            srcs["apple"].append((ref, r["apple"]))
        if r.get("eleven"):
            srcs["eleven"].append((ref, r["eleven"]))
        if r.get("final"):
            srcs["final"].append((ref, r["final"]))
        p, _ = choose(r.get("eleven") or "", [r.get("apple") or ""] + list(r.get("alts") or []))
        if p:
            srcs["pick"].append((ref, p))

    def stats(pairs):
        if not pairs:
            return None
        st = [pick_text(ref)[1] for ref, _ in pairs]
        hit = [pick_text(h)[1] for _, h in pairs]
        with_stock = [(a, b) for a, b in zip(st, hit) if a]
        return {"n": len(pairs),
                "cer_%": round(100 * sum(cer(a, b) for a, b in pairs) / len(pairs), 1),
                "exact_%": round(100 * sum(_norm(a) == _norm(b) for a, b in pairs) / len(pairs), 1),
                "stock_%": round(100 * sum(a == b for a, b in with_stock) / len(with_stock), 1) if with_stock else None}
    return {"rows": len(rs), "runs": sorted({r.get("run") or "" for r in rows()}), **{k: stats(v) for k, v in srcs.items()}}
