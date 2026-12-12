import asyncio

import pytest

from app.clients import kiwoom as K


def test_kiwoom_queue_cap_fails_fast(monkeypatch):
    c = K.KiwoomClient("a", "b") if hasattr(K, "KiwoomClient") else None
    if c is None:
        pytest.skip("client class name")

    async def tok():
        return "t"
    monkeypatch.setattr(c, "_get_token", tok)
    monkeypatch.setattr(K, "QUEUE_WAIT", 0.05)

    async def run():
        await c._call_sem.acquire()  # 앞 호출이 멈춰 있는 상황
        with pytest.raises(K.KiwoomError):
            await c._post("/x", "ka10001", {})
        c._waiting = K.MAX_QUEUE
        with pytest.raises(K.KiwoomError):
            await c._post("/x", "ka10001", {})
    asyncio.run(run())


def test_chat_timeout_answers(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    from app.config import settings

    async def slow(req):
        await asyncio.sleep(5)
    monkeypatch.setattr(main, "handle_chat", slow)
    monkeypatch.setattr(main, "CHAT_TIMEOUT", 0.1)
    h = {"Authorization": f"Bearer {settings.api_token}"} if settings.api_token else {}
    r = TestClient(main.app).post("/v1/chat", json={"message": "삼성전자 얼마야", "device": "dtest1"}, headers=h)
    assert r.status_code == 200 and "늦어지고" in r.json()["reply"]
