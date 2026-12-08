"""출력 JSON → 앱에 보낼 글. 그리고 LLM 없이 만드는 템플릿 브리핑(fallback).

"잠정" 표시와 "해석" 꼬리표는 렌더러가 붙인다. LLM 이 빠뜨려도 빠지지 않게 하려는 것이다.
"""
from __future__ import annotations

from .formatting import kst_stamp

ROLE_KO = {"held": "보유", "watch": "관심"}
DISCLAIMER = "정보 제공용이며 매매 권유가 아닙니다."


def _line_text(ln: dict, facts: dict) -> str:
    text = ln["text"].strip()
    cited = [facts[c] for c in ln.get("cite") or [] if c in facts]
    if any(f.get("provisional") for f in cited) and "잠정" not in text:
        text += " (잠정)"
    if any(f.get("stale") for f in cited) and "지연" not in text:
        text += " (갱신 지연)"
    if ln.get("kind") == "interpretation" and not text.startswith("해석"):
        text = "해석: " + text
    return text


def render_text(output: dict, ctx: dict) -> str:
    facts = ctx["facts"]
    b = ctx["briefing"]
    out = [f"[{b['label']}] {kst_stamp(b['cutoff_at'])} 기준", output["headline"].strip(), "", "■ 시장 전체"]
    out += [f"· {_line_text(ln, facts)}" for ln in output.get("market") or []] or ["· 새로 확인된 시장 자료 없음"]

    out += ["", "■ 내 종목"]
    by_symbol = {h.get("symbol"): h for h in output.get("holdings") or []}
    for h in ctx["holdings"]:
        out.append(f"{h['name']}({h['symbol']}) · {ROLE_KO.get(h['role'], h['role'])}")
        lines = (by_symbol.get(h["symbol"]) or {}).get("lines") or []
        out += [f"  · {_line_text(ln, facts)}" for ln in lines] or ["  · 새로 확인된 자료 없음"]

    if output.get("watch"):
        out += ["", "■ 확인할 것"] + [f"· {_line_text(ln, facts)}" for ln in output["watch"]]
    if ctx["missing"]:
        out += ["", "※ 데이터 없음: " + " / ".join(ctx["missing"])]
    out += ["", DISCLAIMER]
    return "\n".join(out)


def push_text(output: dict, limit: int = 90) -> str:
    text = output["headline"].strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def fallback_output(ctx: dict) -> dict:
    """LLM 이 없거나 검증을 두 번 실패했을 때. 사실 display 를 그대로 나열한다 — 해석 없음."""
    facts = ctx["facts"]

    def line(fid: str) -> dict:
        return {"text": facts[fid]["display"], "cite": [fid], "kind": "fact"}

    m = ctx["market"]
    market = [line(f) for f in m["quotes"] + m["flows"]] + [line(f) for f in m["events"][:3]]

    holdings = []
    for h in ctx["holdings"]:
        ids = h["fact_ids"]
        lines = [line(f) for f in ids["quotes"] + ids["flows"] + ids["anomalies"]]
        for eid in ids["events"][:2]:   # 공시 반응 측정·업종 반응이 있으면 다음 줄에 (해석이 아니라 측정값)
            lines.append(line(eid))
            impact = (facts[eid].get("links", {}).get(h["symbol"]) or {}).get("impact")
            for part in (impact.split(" · ") if impact else []):   # 한 줄이 너무 길지 않게 측정값마다 한 줄
                lines.append({"text": f"└ {part}", "cite": [eid], "kind": "fact"})
        for sid in ids.get("schedule", [])[:2]:
            impact = facts[sid]["links"][h["symbol"]]["impact"]
            lines.append({"text": f"{facts[sid]['display']} — {impact}", "cite": [sid], "kind": "fact"})
        if h.get("no_new_events"):
            lines.append({"text": "새로 확인된 공시·사건 없음", "cite": [], "kind": "note"})
        if not ids["quotes"]:
            lines.append({"text": "시세 데이터 없음", "cite": [], "kind": "note"})
        holdings.append({"symbol": h["symbol"], "lines": lines})

    has_events = any(h["fact_ids"]["events"] for h in ctx["holdings"])
    return {
        # 템플릿 제목에는 숫자를 넣지 않는다 (cite 할 사실이 없는 숫자는 검증에서 막힌다)
        "headline": f"{ctx['briefing']['label']} · " + ("내 종목 새 공시·사건 있음" if has_events else "내 종목 새 공시·사건 없음"),
        "headline_cite": [],
        "market": market,
        "holdings": holdings,
        "watch": [line(f) for f in ctx["schedule"][:3]],
    }
