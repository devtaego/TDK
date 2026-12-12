"""코스피·코스닥·환율 질문."""
import asyncio

from app.chat import rule_based
from app.schemas import IndexQuote
from app.services.market import market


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


def test_chart_uses_today_close(monkeypatch):
    """선 차트는 오늘 포함 일봉 종가로, 오늘 칸은 지금 가격 (history가 어제까지라 끝이 반대로 보이던 것)."""
    from datetime import datetime
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from app.briefing import KST
    from app.main import app
    from app.services.market import market
    today = datetime.now(KST).strftime("%Y%m%d")

    async def hist(code, days=20):
        return [186200.0, 182400.0]

    async def ohlc(code, period="d", n=60):
        return [["20261208", 1, 1, 1, 186200.0, 1], ["20261209", 1, 1, 1, 182400.0, 1], [today, 183000, 185000, 182000, 184000.0, 1]]

    async def quote(code):
        return SimpleNamespace(price=186500)
    monkeypatch.setattr(market, "history", hist)
    monkeypatch.setattr(market, "ohlc", ohlc)
    monkeypatch.setattr(market, "quote", quote)
    j = TestClient(app).get("/v1/chart/005930").json()
    assert j["closes"] == [186200.0, 182400.0, 186500.0]
    assert j["ohlc"][-1][2] == 186500.0 and j["ohlc"][-1][4] == 186500.0
