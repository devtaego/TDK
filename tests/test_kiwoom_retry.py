import asyncio

import httpx

from app.clients import kiwoom


def test_429_is_retried_then_succeeds(monkeypatch):
    calls = {"stkinfo": 0}

    def handler(request):
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json={"token": "t", "expires_dt": "20991231235959"})
        calls["stkinfo"] += 1
        if calls["stkinfo"] == 1:  # 첫 호출은 요청 과다(429)
            return httpx.Response(429, json={})
        return httpx.Response(200, json={"return_code": 0, "stk_nm": "삼성전자", "cur_prc": "+71300", "flu_rt": "-1.5"})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(kiwoom.asyncio, "sleep", _no_sleep)

    async def run():
        kc = kiwoom.KiwoomClient("k", "s", True)
        try:
            return await kc.stock_info("005930")
        finally:
            await kc.aclose()

    q = asyncio.run(run())
    assert calls["stkinfo"] == 2  # 한 번 재시도해서 성공
    assert q.name == "삼성전자"
    assert q.price == 71300.0


async def _no_sleep(_seconds):
    return None
