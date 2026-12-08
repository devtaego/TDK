"""아침 브리핑 국내 주요 지표 문장."""
from app.briefing import macro_speech
from app.clients import supabase


def test_macro_speech():
    rows = supabase.macro_rows({
        "BOK_BASE_RATE": {"period_end": "2026-12-03", "value": "3.25"},
        "KR_UNEMPLOYMENT_RATE_SA": {"period_end": "2026-10-31", "value": "2.5"},
        "KR_GDP_YOY": {"period_end": "2026-09-30", "value": "3.4"},
    })
    assert macro_speech("normal", rows) == "국내 주요 지표, 기준금리 3.25%, 10월 실업률 2.5%, 3분기 경제성장률 3.4%."


def test_morning_macro_item_reads_fx_and_ktb(monkeypatch):
    """backend 에서 옮김 (2026-12-09): 아침 '국내 주요 지표' 에 원·달러 환율·국고채도 말한다."""
    import asyncio
    import os
    os.environ.setdefault("DB_PATH", "test_air.db")
    from app import briefing
    from app.schemas import IndexQuote
    from app.services.market import market
    from app.speech import market_rates_speech
    from tests.fixtures import install

    q = lambda v: IndexQuote(name="x", value=v, change_rate=0.0, as_of="2026-12-08")  # noqa: E731
    rates = [("원·달러 환율", "KRW", q(1432.5)), ("국고채 3년", "%", q(2.91)), ("국고채 10년", "%", q(3.2))]
    assert market_rates_speech(rates) == "원·달러 환율 1,432.5원, 국고채 3년 2.91%, 국고채 10년 3.2%"

    install(monkeypatch)

    async def kr_market_rates():
        return rates

    async def macro():
        return []

    monkeypatch.setattr(market, "kr_market_rates", kr_market_rates)
    monkeypatch.setattr(market, "macro", macro)
    r = asyncio.run(briefing.build_briefing("demo", "morning", mark=False))
    item = next(i for i in r.items if i.kind == "macro")  # 기준금리 등이 없어도 환율·국고채만으로 항목이 생긴다
    assert item.speech == "원·달러 환율 1,432.5원, 국고채 3년 2.91%, 국고채 10년 3.2%."
    assert item.data["rates"][0] == {"label": "원·달러 환율", "unit": "KRW", "value": 1432.5, "as_of": "2026-12-08"}
