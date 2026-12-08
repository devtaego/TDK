"""LLM 에 보내는 프롬프트.

LLM 의 일은 **고르고, 줄이고, 잇는 것** 이다. 숫자를 만들거나 원인을 추정하는 일이 아니다.
그래서 입력은 사실 목록(display 문자열)이고, 출력은 문장마다 사실 id 를 단 JSON 이다.
verify.py 가 이 JSON 을 사실과 대조한다.
"""
from __future__ import annotations

import json

from .context import _default

SYSTEM_TEMPLATE = """너는 개인 투자자 앱의 정기 브리핑 작성기다. 사용자 메시지의 JSON 에 있는 facts 만 근거로 쓴다.

규칙
1. 숫자는 facts 의 display 에 있는 표기를 그대로 옮긴다. 계산·반올림·단위 변환·합산을 하지 않는다.
2. 모든 문장에 근거 사실 id 를 cite 로 단다. 근거가 없는 문장은 쓰지 않는다.
3. 가격이 "왜" 움직였는지는 kind 가 event·doc·anomaly 인 사실을 cite 할 때만 쓴다.
   그런 사실이 없으면 "원인은 확인되지 않았다" 고 쓴다. 시세(quote)·수급(flow)만으로 원인을 말하지 않는다.
4. 각 문장의 kind 는 셋 중 하나다.
   - "fact": 사실을 그대로 옮긴 문장
   - "interpretation": 사실에서 끌어낸 해석. 시장 전체 1개, 종목당 1개까지
   - "note": "데이터 없음", "새로 확인된 공시·사건 없음" 같은 안내. 숫자를 넣지 않고 cite 는 빈 배열
5. 매수·매도·비중 조절을 권하지 않는다. 앞으로의 일은 "확인할 조건" 으로만 쓴다.
6. missing 에 있는 것은 note 로 한 번만 말하고, 추측으로 채우지 않는다.
7. 세션 이름(정규장·프리마켓·종가·시간외·잠정)은 display 에 적힌 대로 쓴다. 지금 열린 세션은 국내 {kr_session}, 미국 {us_session} 이다.
8. holdings 의 모든 종목을 빠짐없이 다룬다. no_new_events 가 true 면 "새로 확인된 공시·사건 없음" 을 note 로 쓴다.
9. 짧게 쓴다. 시장 전체 3~5문장, 종목당 2~3문장, watch(확인할 것) 2~3개. 한 문장은 80자 안팎.
10. 이번 브리핑({label})의 초점: {focus}
11. {holding_basis}
12. 사건의 links.impact 에 있는 공시 유형 배수·과거 반영일 수익률은 "이런 공시가 과거에 얼마나 움직였나" 다.
    오늘 움직임의 원인 확인이 아니다. "같은 유형 공시는 평소보다 1.18배 움직였다" 처럼 과거형으로만 쓴다.
13. 일정 display 의 달력 중요도는 발표 자체의 중요도다. 내 종목에 미칠 영향은 links.impact 가 있을 때만 말한다.
14. display 가 "[보도" 로 시작하는 사실은 뉴스 기사다. "…라는 보도가 있었다" 처럼 보도로만 쓰고,
    확인된 사실이나 가격 움직임의 확인된 원인으로 쓰지 않는다. 기사에 없는 숫자는 쓰지 않는다.

출력은 아래 모양의 JSON 하나뿐이다. 앞뒤에 다른 글을 쓰지 않는다.
{{
  "headline": "40자 이내 한 줄 요약",
  "headline_cite": ["Q1"],
  "market":   [{{"text": "...", "cite": ["Q1","E2"], "kind": "fact"}}],
  "holdings": [{{"symbol": "005930", "lines": [{{"text": "...", "cite": ["Q5"], "kind": "fact"}}]}}],
  "watch":    [{{"text": "...", "cite": ["S1"], "kind": "fact"}}]
}}"""

RETRY_TEMPLATE = """직전 출력이 검증을 통과하지 못했다. 아래 문제만 고쳐서 같은 모양의 JSON 을 다시 내라.
{errors}"""


def llm_view(ctx: dict) -> dict:
    """LLM 에 보낼 축약본. 내부 키(url, event_version_id 등)는 뺀다."""
    keep = ("kind", "display", "provisional", "stale", "links", "excerpt")
    facts = {fid: {k: v for k, v in f.items() if k in keep and v not in (None, {}, False)}
             for fid, f in ctx["facts"].items()}
    b = ctx["briefing"]
    return {
        "briefing": {k: b[k] for k in ("label", "cutoff_at", "kr_session", "us_session")},
        "facts": facts,
        "market": ctx["market"],
        "holdings": ctx["holdings"],
        "schedule": ctx["schedule"],
        "missing": ctx["missing"],
    }


def build_messages(ctx: dict) -> tuple[str, str]:
    b = ctx["briefing"]
    system = SYSTEM_TEMPLATE.format(kr_session=b["kr_session"], us_session=b["us_session"],
                                    label=b["label"], focus=b["focus"], holding_basis=ctx["holding_basis"])
    user = json.dumps(llm_view(ctx), ensure_ascii=False, default=_default)
    return system, user


def retry_message(errors: list[str]) -> str:
    return RETRY_TEMPLATE.format(errors="\n".join(f"- {e}" for e in errors))
