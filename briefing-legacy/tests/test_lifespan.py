from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.main import app
from app.services.market import market


def test_shutdown_closes_kiwoom_client(monkeypatch):
    fake = AsyncMock()  # aclose()가 호출되는지만 확인
    monkeypatch.setattr(market, "kiwoom", fake)
    with TestClient(app) as client:  # with 블록을 빠져나올 때 lifespan 종료 처리가 실행됨
        assert client.get("/health").status_code == 200
    fake.aclose.assert_awaited_once()
