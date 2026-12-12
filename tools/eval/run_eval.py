"""키바 정확도 측정. 발표의 '측정 전' 칸을 실제 숫자로 채우기 위한 스크립트.

  python tools/eval/run_eval.py              # 고정 데이터(테스트와 같은 값)로: 종목 인식·의도·수치 일치율
  python tools/eval/run_eval.py --url http://localhost:8000 --token ...   # 실제 서버로: 위 + 응답 시간

재는 것
- 종목 인식률: 질문에서 맞는 종목을 찾았나 (정식·줄임말·받아쓰기 오류별)
- 의도 정확도: 답에 쓴 도구가 기대한 도구인가
- 수치 일치율: 답 속 숫자 중 같은 시점 조회값으로 설명되는 숫자의 비율 (app/factcheck.py 기준)
- 응답 시간: 질문을 보내고 답 글자를 받을 때까지 (중앙값, 95분위)
결과는 tools/eval/result.json 에 남긴다.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from questions import build  # noqa: E402


def _offline():
    import tests.conftest  # noqa: F401  (.env 키를 비움)
    from tests import fixtures

    class MP:
        def setattr(self, o, a, v=None, raising=True):
            setattr(o, a, v)
    fixtures.install(MP())
    # 전체 종목 목록: 맥처럼 받아 둔 캐시가 있으면 그것을, 없으면 평가 종목 이름만 넣는다
    from app.services import market as m
    from app import stt_fix
    from questions import STOCKS
    cache = ROOT / m.LISTED_CACHE
    listed = {}
    if cache.is_file():
        try:
            d = json.loads(cache.read_text())
            listed = d.get("names", d) if isinstance(d, dict) else {}
        except Exception:
            listed = {}
    if not listed:
        listed = {name: code for code, name, *_ in STOCKS}
    m._listed = listed
    stt_fix._SPAN_IDX["n"] = -1
    return "listed cache" if cache.is_file() else "eval names only"


def p95(xs):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))] if xs else 0.0


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url")
    ap.add_argument("--token", default="")
    a = ap.parse_args()
    master = "server" if a.url else _offline()
    from app import chat, factcheck as fc
    from app.services.market import market
    from app.schemas import ChatRequest

    qs = build()
    rows = []
    client = None
    if a.url:
        import httpx
        client = httpx.AsyncClient(timeout=30, headers={"Authorization": f"Bearer {a.token}"} if a.token else {})
    for i, (q, code, tool, kind) in enumerate(qs):
        fixed, got = chat.pick_text(q)  # 서버와 같은 규칙으로 보정·종목 인식
        # 같은 시점 조회값: 질문 직전과 직후에 기대 도구·잔고를 조회 (장중엔 그 사이 값이 바뀔 수 있어 둘 다 근거로 씀)
        async def snap(retry=True):
            o, ok = [], True
            for name in (set(tool.split("|")) | {"get_portfolio", "get_quote"}) - {"*"}:
                try:
                    r_ = await chat.run_tool(name, {"stock": fixed})
                    ok = ok and not (isinstance(r_, dict) and r_.get("error") and name != "get_quote")
                    o.append(r_)
                except Exception:
                    ok = False
            try:
                hs_ = await market.holdings(stale_ok=30)
                ok = ok and bool(hs_)
                o.append([h.model_dump() | {"profit_rate": h.profit_rate} for h in hs_])
            except Exception:
                ok = False
            if not ok and retry:  # 키움 호출 한도로 근거 조회가 빠졌으면 잠깐 쉬고 한 번 더
                await asyncio.sleep(1.5)
                o2, ok = await snap(False)
                o += o2
            return o, ok
        before, ok1 = await snap()
        t0 = time.perf_counter()
        if client:
            # 사용자별 분당 상한에 걸리지 않게 문항마다 다른 평가용 사용자로 보냄 (시연 사용자 한도와 섞이지 않음)
            for _try in range(3):
                resp = await client.post(f"{a.url}/v1/chat", json={"user_id": f"eval-{i}", "device": "eval", "message": q, "session_id": f"eval{i}"})
                if resp.status_code != 429:
                    break
                await asyncio.sleep(6)
            if resp.status_code != 200:
                rows.append(dict(q=q, kind=kind, code=code, got=got, tool=tool, used=[], ms=0, nums=0, bad=[], reply=f"HTTP {resp.status_code}", skipped=True))
                continue
            r = resp.json()
            reply, used = r.get("reply", ""), r.get("tools_used", [])
        else:
            r = await chat.handle_chat(ChatRequest(user_id="eval", message=q, session_id=f"eval{i}"))
            reply, used = r.reply, r.tools_used
        ms = (time.perf_counter() - t0) * 1000
        after, ok2 = await snap()
        outs = before + after
        for name in set(used or []) - set(tool.split("|")) - {"get_portfolio", "get_quote"}:
            try:
                outs.append(await chat.run_tool(name, {"stock": fixed}))
            except Exception:
                pass
        nums = [s for s in fc.spoken_numbers(reply) if fc.checkable(s)]
        bad = fc.unverified(reply, fc.Sources.build(outs, q))
        rows.append(dict(q=q, kind=kind, code=code, got=got, tool=tool, used=used, ms=round(ms),
                         nums=len(nums), bad=bad, reply=reply, src_ok=ok1 or ok2))

    def rate(xs):
        xs = list(xs)
        return round(100 * sum(xs) / len(xs), 1) if xs else None
    skipped = sum(1 for r in rows if r.get("skipped"))
    rows = [r for r in rows if not r.get("skipped")]
    stock_rows = [r for r in rows if r["code"]]
    summary = {
        "mode": ("live " + a.url) if a.url else "offline(fixtures)", "stock_master": master,
        "questions": len(rows), "skipped_http_errors": skipped,
        "stock_recognition_%": rate(r["got"] == r["code"] for r in stock_rows),
        "stock_recognition_by_kind_%": {k: rate(r["got"] == r["code"] for r in stock_rows if r["kind"] == k)
                                         for k in ("정식", "줄임말", "발음 오류", "일반")},
        "intent_%": rate((r["used"] or [""])[0] in r["tool"].split("|") for r in rows if r["tool"] != "*"),
        "llm_answers": sum(1 for r in rows if r["tool"] == "*" and r["used"]),
        "numbers_checked": sum(r["nums"] for r in rows if r["src_ok"]),
        "number_match_%": rate([1] * (sum(r["nums"] for r in rows if r["src_ok"]) - sum(len(r["bad"]) for r in rows if r["src_ok"]))
                               + [0] * sum(len(r["bad"]) for r in rows if r["src_ok"])),
        "rows_source_fetch_failed": sum(1 for r in rows if not r["src_ok"]),
        "latency_ms_p50": round(statistics.median(r["ms"] for r in rows)),
        "latency_ms_p95": round(p95([r["ms"] for r in rows])),
    }
    out = Path(__file__).with_name("result.json")
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    miss = [r for r in rows if (r["code"] and r["got"] != r["code"]) or (r["tool"] != "*" and (r["used"] or [""])[0] not in r["tool"].split("|")) or r["bad"]]
    for r in miss[:40]:
        print("X", r["q"], "| 종목", r["got"], "기대", r["code"], "| 도구", r["used"], "기대", r["tool"], "| 숫자", r["bad"])
    if client:
        await client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
