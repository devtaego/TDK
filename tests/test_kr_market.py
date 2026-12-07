"""코스피·코스닥·환율 질문."""
import asyncio

from app.chat import _simple_market, rule_based
from app.schemas import IndexQuote
from app.services.market import market


def test_simple_market():
    assert _simple_market("코스피 어때")
    assert _simple_market("환율 얼마야")
    assert not _simple_market("코스피 왜 내렸어")


def test_rule_kr_indices(monkeypatch):
    async def kr():
        return [IndexQuote(name="코스피", value=2650.31, change_rate=0.42), IndexQuote(name="코스닥", value=812.5, change_rate=-0.8)]

    async def fx():
        return IndexQuote(name="원·달러 환율", value=1385.2, change_rate=0.1)
    monkeypatch.setattr(market, "kr_indices", kr)
    monkeypatch.setattr(market, "fx", fx)
    r, _ = asyncio.run(rule_based("코스닥 어때", "normal"))
    assert "코스닥은 812.50" in r and "코스피" not in r
    r, _ = asyncio.run(rule_based("코스피 코스닥 알려줘", "normal"))
    assert "코스피는" in r and "코스닥은" in r
    r, _ = asyncio.run(rule_based("환율 얼마야", "normal"))
    assert "1,385.2원" in r


def test_chart_endpoint(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services.market import market

    async def hist(code, days=20):
        return [100.0, 101.0, 99.5]
    monkeypatch.setattr(market, "history", hist)
    c = TestClient(app)
    assert c.get("/v1/chart/005930").json()["closes"] == [100.0, 101.0, 99.5]
    assert c.get("/v1/chart/abc").status_code == 404
