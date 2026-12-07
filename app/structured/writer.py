"""사실 묶음 → 브리핑 문장.

LLM 의 일은 고르고, 줄이고, 잇는 것이다. 숫자를 만들거나 원인을 추정하지 않는다.
ANTHROPIC_API_KEY 가 없거나, 검증을 두 번 실패하거나, 호출이 실패하면 규칙 기반 문장(rules_output)으로 보낸다.
"잠정"·"해석:" 꼬리표는 마무리 단계(finalize)가 붙인다 — LLM 이 빠뜨려도 빠지지 않는다.
"""
from __future__ import annotations

import json
import logging
import re

from ..config import settings
from .verify import verify_output

log = logging.getLogger("air.structured.writer")

from ..briefing import GREETING  # 기존 /v1/briefing 과 같은 인사말 (키바)
LABEL = {"morning": "아침", "lunch": "점심", "close": "장 마감", "night": "잠들기 전", "weekend": "주말"}
FOCUS = {
    "morning": "밤사이 미국장 마감 결과와 오늘 국내장 전에 알아야 할 변수. 종목별 밤사이 공시·뉴스, 직전 가격, 오늘 확인할 위험과 촉매.",
    "lunch": "오전 국내장 흐름. 종목별 현재가·등락률, 거래량·수급이 평소와 다른지, 오전 공시·뉴스, 오후에 이어질 조건과 반전 위험.",
    "close": "국내장 마감 결과. 종목별 종가·거래량·수급과 확인된 사건, 오늘 밤 미국장에서 볼 것.",
    "night": "미국장 흐름(겨울엔 22시대가 프리마켓). 미국 종목 현재가, 장 마감 뒤 나온 국내 공시, 내일 일정과 다음 거래일 확인할 조건.",
    "weekend": "지난주 마감 기준 정리와 다음 주 일정.",
}
MODE_GUIDE = {
    "easy": "투자 초보에게 말하듯 용어를 풀어서. 숫자는 꼭 필요한 것만.",
    "normal": "일반 투자자 눈높이로 핵심 숫자와 함께.",
    "investor": "숙련 투자자에게 숫자 위주로 군더더기 없이.",
}

SYSTEM = """너는 키움증권 영웅문 안의 음성 투자 비서 '키바'의 {label} 브리핑 작성기다.
사용자 메시지의 JSON facts 만 근거로 쓴다. 사용자는 화면(text)을 보거나 이어폰으로 음성(speech)을 듣는다.

규칙
1. text 의 숫자는 cite 한 사실의 display 표기를 그대로, speech 의 숫자는 그 사실의 speech 표기를 그대로 옮긴다.
   계산·반올림·단위 변환·합산을 하지 않는다.
2. 모든 문장에 근거 사실 id 를 cite 로 단다. 근거 없는 문장은 쓰지 않는다.
3. 가격이 왜 움직였는지는 kind 가 disclosure·news·event·anomaly·doc 인 사실을 cite 할 때만 말한다.
   그런 사실이 없으면 "확인된 공시·뉴스는 없어요" 라고 말한다. 시세·수급만으로 원인을 말하지 않는다.
   anomaly(이상 변동 판정)는 '평소보다 크게 움직였다' 는 사실이지 원인이 아니다.
   precedent(과거 비슷한 공시 뒤 반응)는 지난 기록일 뿐이다. 이번에도 그렇다고 말하지 않는다.
   schedule 의 links(업종 과거 반응)도 지난 기록이다. "측정 기록 부족" 이면 숫자 없이 그렇게만 말한다.
4. kind: "fact"(사실 그대로) / "interpretation"(사실에서 끌어낸 해석, 시장 1개·종목당 1개까지) /
   "note"("데이터 없음", "새로 확인된 공시·뉴스 없음" 같은 안내. 숫자 금지, cite 빈 배열).
5. 매수·매도·비중 조절을 권하지 않고 주가를 예측하지 않는다. 앞으로의 일은 "확인할 조건" 으로만 쓴다.
6. missing 의 항목은 추측으로 채우지 않는다. 사용자에게 중요한 것만 note 로 한 번 말한다.
7. 세션 표기(장중 잠정·종가·직전 종가·세션 구분 미확인 등)는 display 에 적힌 대로 쓴다.
   지금 열린 세션: 국내 {kr_session}, 미국 {us_session}.
8. holdings 의 모든 종목을 다룬다 (code 를 그대로). 보유(held)를 관심(watch)보다 먼저.
9. speech 는 귀로 듣는 문장: 짧게, 괄호·기호·마크다운 없이. 시장 3~4문장, 종목당 1~3문장, watch 2~3개.
10. 이번 초점: {focus}
11. 설명 방식: {mode_guide}  ({holding_basis})

출력은 JSON 하나뿐이다:
{{"headline": "30자 이내 푸시 제목", "headline_cite": [],
  "market":   [{{"text": "...", "speech": "...", "cite": ["I1"], "kind": "fact"}}],
  "holdings": [{{"code": "005930", "lines": [{{"text": "...", "speech": "...", "cite": ["Q1"], "kind": "fact"}}]}}],
  "watch":    [{{"text": "...", "speech": "...", "cite": ["S1"], "kind": "fact"}}]}}"""


def llm_view(ctx: dict) -> dict:
    keep = ("kind", "display", "speech", "provisional", "stale", "links")
    return {
        "briefing": ctx["briefing"],
        "facts": {k: {f: v for f, v in fact.items() if f in keep and v not in (None, {}, False)}
                  for k, fact in ctx["facts"].items()},
        "market": ctx["market"],
        "holdings": [{k: e[k] for k in ("code", "name", "role", "change_rate", "fact_ids", "no_new_events")}
                     for e in ctx["holdings"]],
        "schedule": ctx["schedule"],
        "missing": ctx["missing"],
    }


def messages(ctx: dict) -> tuple[str, str]:
    slot = ctx["briefing"]["slot"]
    system = SYSTEM.format(label=LABEL[slot], focus=FOCUS[slot], mode_guide=MODE_GUIDE[ctx["mode"]],
                           holding_basis=ctx["holding_basis"], kr_session=ctx["briefing"]["kr_session"],
                           us_session=ctx["briefing"]["us_session"])
    return system, json.dumps(llm_view(ctx), ensure_ascii=False, default=str)


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("JSON 객체가 없다")
    return json.loads(text[a:b + 1])


# ---------- 규칙 기반 (LLM 없을 때·실패할 때) ----------
def _line(f: dict) -> dict:
    return {"text": f["display"], "speech": f["speech"], "cite": [f["id"]], "kind": "fact"}


def _note(text: str) -> dict:
    return {"text": text, "speech": text, "cite": [], "kind": "note"}


def rules_output(ctx: dict) -> dict:
    facts = ctx["facts"]
    market = [_line(facts[i]) for i in ctx["market"][:6]]
    holdings = []
    for e in sorted(ctx["holdings"], key=lambda e: e["role"] != "held"):
        ids = e["fact_ids"]
        lines = [_line(facts[i]) for i in ids["quote"] + ids["position"][:1] + ids["flow"] + ids["anomaly"]]
        lines += [_line(facts[i]) for i in (ids["disclosure"] + ids["news"])[:2]]
        lines += [_line(facts[i]) for i in ids["precedent"][:1]]
        if not ids["quote"]:
            lines.append(_note(f"{e['name']} 시세를 가져오지 못했어요"))
        if e["no_new_events"]:
            moved = abs(e.get("change_rate") or 0) >= 2
            lines.append(_note("크게 움직였지만 확인된 공시·뉴스는 없어요" if moved else "새로 확인된 공시·뉴스는 없어요"))
        for sid in ids["schedule"][:1]:
            f = facts[sid]
            lines.append({"text": f"{f['display']} — {f['links'][e['code']]['impact']}",
                          "speech": f"{f['speech']} 일정이 있어요", "cite": [sid], "kind": "fact"})
        holdings.append({"code": e["code"], "lines": lines})
    watch = [_line(facts[i]) for i in ctx["schedule"][:3]]
    return {"headline": f"{LABEL[ctx['briefing']['slot']]} 브리핑이 도착했어요",
            "headline_cite": [], "market": market, "holdings": holdings, "watch": watch}


# ---------- 마무리 ----------
def finalize(output: dict, ctx: dict) -> dict:
    """잠정·지연 꼬리표, 해석 표시, 빠진 종목 채우기, 대본 만들기."""
    facts = ctx["facts"]

    def tag(ln: dict) -> dict:
        ln = dict(ln)
        cited = [facts[c] for c in ln.get("cite") or [] if c in facts]
        if any(f.get("provisional") for f in cited) and "잠정" not in ln["text"]:
            ln["text"] += " (잠정)"
        if any(f.get("stale") for f in cited) and "지연" not in ln["text"] and "최신 세션 아님" not in ln["text"]:
            ln["text"] += " (최신 세션 아님)"
        if ln.get("kind") == "interpretation" and not ln["text"].startswith("해석"):
            ln["text"] = "해석: " + ln["text"]
        return ln

    by_code = {h.get("code"): h for h in output.get("holdings") or []}
    holdings = []
    for e in sorted(ctx["holdings"], key=lambda e: e["role"] != "held"):
        lines = [tag(ln) for ln in (by_code.get(e["code"]) or {}).get("lines") or []]
        holdings.append({"code": e["code"], "name": e["name"], "role": e["role"],
                         "lines": lines or [_note("새로 확인된 자료가 없어요")]})
    market = [tag(ln) for ln in output.get("market") or []]
    watch = [tag(ln) for ln in output.get("watch") or []]

    slot = ctx["briefing"]["slot"]
    spoken = [GREETING[slot]]
    if market:
        spoken += ["먼저 시장 전체예요."] + [ln["speech"] for ln in market]
    for h in holdings:
        first = h["lines"][0]["speech"] if h["lines"] else ""
        spoken += ([] if first.startswith(h["name"]) else [f"{h['name']}."]) + [ln["speech"] for ln in h["lines"]]
    if watch:
        spoken += ["확인할 일정이에요."] + [ln["speech"] for ln in watch]
    spoken.append("궁금한 점이 있으면 바로 물어보세요.")
    script = " ".join(x if x.endswith((".", "?", "!")) else x + "." for x in (s.strip() for s in spoken) if x)
    return {"headline": output["headline"].strip()[:40], "market": market, "holdings": holdings,
            "watch": watch, "script": script}


async def _call_llm(system: str, history: list[dict]) -> str:
    """하루 LLM 상한(budget.take_llm)을 대화와 같이 쓴다. 넘으면 예외 → 규칙 기반으로."""
    from .. import budget
    if not budget.take_llm():
        raise RuntimeError("하루 LLM 호출 상한에 걸림")
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    resp = await client.messages.create(model=settings.briefing_llm_model or settings.llm_model,
                                        max_tokens=2500, system=system, messages=history)
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


async def write(ctx: dict, use_llm: bool = True) -> dict:
    attempts: list[dict] = []
    if use_llm and settings.llm_enabled:
        system, user = messages(ctx)
        history = [{"role": "user", "content": user}]
        for _ in range(2):
            try:
                raw = await _call_llm(system, history)
                out = parse_json(raw)
                result = verify_output(out, ctx)
            except Exception as e:  # 호출·파싱 실패 → 규칙 기반으로
                log.warning("브리핑 LLM 실패: %s", e)
                attempts.append({"ok": False, "errors": [f"E1 {type(e).__name__}: {e}"], "warnings": []})
                break
            attempts.append(result)
            if result["ok"]:
                return {**finalize(out, ctx), "generator": "llm",
                        "verification": {"final": result, "attempts": attempts}}
            history += [{"role": "assistant", "content": raw},
                        {"role": "user", "content": "검증 실패. 아래만 고쳐 같은 모양의 JSON 을 다시 내라.\n"
                                                    + "\n".join(result["errors"])}]
    out = rules_output(ctx)
    result = verify_output(out, ctx)
    return {**finalize(out, ctx), "generator": "rules", "verification": {"final": result, "attempts": attempts}}
