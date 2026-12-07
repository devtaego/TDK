"""구조화 브리핑: ① 시장 전체 ② 내 종목 ③ 확인할 것. 문장마다 근거 사실 id(cite)가 붙는다.

설계는 data_analysis 브랜치 flows/07-briefing (2026-12-07) 을 따른다.
  - 숫자는 서버가 고정하고 LLM 은 옮기기만 한다 (facts.py)
  - LLM 출력은 verify.py 가 대조한다: 지어낸 숫자, 근거 없는 원인, 매매 권유
  - 실패하거나 키·하루 상한이 없으면 규칙 기반 문장
차이: flows/07 은 시세를 Supabase(market_quotes)에서 읽지만 여기서는 키움에서 바로 받는다.
이 서버는 Supabase 에 쓰지 않으므로(air_db 는 읽기 전용) briefing_runs 기록은 하지 않는다.
"""
from __future__ import annotations

from datetime import datetime

from .. import storage
from ..schemas import BriefingFact, StructuredBriefingResponse
from .facts import build_context
from .slots import KST
from .writer import write


async def build_structured_briefing(user_id: str, slot: str | None = None, mark: bool = True,
                                    use_llm: bool = True, now: datetime | None = None) -> StructuredBriefingResponse:
    from ..briefing import auto_slot

    now = (now or datetime.now(KST)).astimezone(KST)
    slot = slot or auto_slot(now)
    ctx = await build_context(user_id, slot, now)
    res = await write(ctx, use_llm=use_llm)

    if mark:  # 읽어 준 공시·뉴스는 24시간 동안 다시 넣지 않는다 (기존 /v1/briefing 과 같은 키)
        cited = {c for sec in (res["market"], res["watch"], *(h["lines"] for h in res["holdings"]))
                 for ln in sec for c in ln.get("cite", [])}
        storage.mark_delivered(user_id, [f["dedup_key"] for f in ctx["facts"].values()
                                         if f["id"] in cited and f.get("dedup_key")])
    w = ctx["window"]
    return StructuredBriefingResponse(
        slot=slot, generated_at=datetime.now(KST), cutoff_at=w.cutoff_at, events_from=w.events_from,
        mode=ctx["mode"], headline=res["headline"], market=res["market"], holdings=res["holdings"],
        watch=res["watch"], missing=ctx["missing"],
        facts=[BriefingFact(**{k: v for k, v in f.items() if k in BriefingFact.model_fields})
               for f in ctx["facts"].values()],
        script=res["script"], generator=res["generator"], verification=res["verification"],
    )
