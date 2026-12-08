"""환율·국고채 일별 (ECOS → air.economic_observations) 읽기와 대화 문장."""
import asyncio
from datetime import date, datetime

from app import clock
from app.chat import rule_based
from app.clients import supabase
from app.services.market import market


def _row(sid, d, v, seen="2026-12-08T01:00:00+00:00"):
    return {"series_id": sid, "period_end": d, "value": v, "last_observed_at": seen}


def test_market_rate_quotes_latest_two_days_and_latest_version():
    rows = [  # 날짜 내림차순, 같은 날은 최근 판 먼저 (MARKET_RATES_SQL 정렬)
        _row("KR_USDKRW_CLOSE", "2026-12-07", "1314.4", "2026-12-08T02:00:00+00:00"),
        _row("KR_USDKRW_CLOSE", "2026-12-07", "1313.0", "2026-12-08T01:00:00+00:00"),  # 예전 판
        _row("KR_USDKRW_CLOSE", "2026-12-04", "1322.7"),
        _row("KR_KTB_3Y", "2026-12-07", "3.704"),  # 하루뿐 → 뺀다
    ]
    out = supabase.market_rate_quotes(rows)
    assert [n for n, _, _ in out] == ["원·달러 환율"]
    name, unit, q = out[0]
    assert unit == "KRW" and q.value == 1314.4 and q.prev == 1322.7 and q.as_of == "2026-12-07"
    assert round(q.change_rate, 3) == round((1314.4 / 1322.7 - 1) * 100, 3)


def test_fx_prefers_ecos(monkeypatch):
    from app.schemas import IndexQuote

    async def rates():
        return [("원·달러 환율", "KRW", IndexQuote(name="원·달러 환율", value=1314.4, change_rate=-0.63, as_of="2026-12-07"))]
    monkeypatch.setattr(market, "kr_market_rates", rates)
    assert asyncio.run(market.fx()).as_of == "2026-12-07"


def test_chat_fx_says_the_day(monkeypatch):
    from app.schemas import IndexQuote

    async def fx():
        return IndexQuote(name="원·달러 환율", value=1314.4, change_rate=-0.63, as_of="2026-12-07")
    monkeypatch.setattr(market, "fx", fx)
    monkeypatch.setattr(clock, "now_kst", lambda: datetime(2026, 12, 8, 10, 0, tzinfo=clock.KST))
    r, _ = asyncio.run(rule_based("환율 얼마야", "normal"))
    assert "어제 기준 1달러에 1,314.4원" in r
