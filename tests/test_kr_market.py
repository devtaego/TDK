"""코스피·코스닥·환율 질문."""
import asyncio

from app.schemas import IndexQuote
from app.services.market import market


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
