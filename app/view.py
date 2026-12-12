"""화면용 답변 카드 데이터. 말(reply)은 그대로 두고, 다시 볼 때 읽기 쉽게 숫자만 구조로 내려준다.

- quote: 시세 질문 → 현재가·등락, 보유 중이면 수량·평균 단가·손익
- pf: 수익률·보유 종목 질문 → 전체 평가금액·손익·수익률, 종목별 수익률(높은 순)
그 밖의 답은 None (앱이 문장을 항목별로 나눠 보여 줌). 추천·예측 문구는 없음.
"""
from __future__ import annotations

import logging

from .services.market import market

log = logging.getLogger(__name__)


async def build_view(text: str, used: list[str]) -> dict | None:
    try:
        code = market.resolve_code(text)
        if "get_quote" in used and code:
            q = await market.quote(code)
            if not q:
                return None
            v: dict = {"kind": "quote", "code": code, "name": q.name, "price": q.price, "cur": q.currency, "chg": round(q.change_rate, 2)}
            h = next((x for x in await market.holdings(stale_ok=120) if x.code == code), None)
            if h:
                v.update(qty=h.qty, avg=h.avg_price, pr=round(h.profit_rate, 2), pnl=round(h.qty * (h.price - h.avg_price)))
            return v
        if "get_portfolio" in used and not code:
            hs = await market.holdings(stale_ok=120)
            if not hs:
                return None
            total = sum(h.value for h in hs)
            cost = sum(h.qty * h.avg_price for h in hs)
            rows = sorted(({"name": h.name, "pr": round(h.profit_rate, 2), "chg": round(h.change_rate, 2), "value": round(h.value), "pnl": round(h.qty * (h.price - h.avg_price))} for h in hs),
                          key=lambda r: -r["pr"])
            day = sum(h.value - h.value / (1 + h.change_rate / 100) for h in hs if h.change_rate > -100)  # 말 답·홈과 같은 '오늘' 기준
            prev = total - day
            return {"kind": "pf", "total": round(total), "pnl": round(total - cost),
                    "pr": round((total / cost - 1) * 100, 2) if cost else 0.0, "rows": rows,
                    "day": round(day), "dp": round(day / prev * 100, 2) if prev else 0.0}
    except Exception:  # 화면 카드는 덤: 실패해도 답은 그대로
        log.exception("view")
        return None
    return None
