import asyncio
import json
from datetime import datetime, timedelta

import httpx

from app.clients.kiwoom import KiwoomClient, KiwoomError
from app.schemas import Quote


def test_us_quote_sends_exchange_and_parses_signed_strings():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["api_id"] = req.headers["api-id"]
        seen["path"] = req.url.path
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"stk_nm": "인베스코 ETF", "cur_prc": "-654.4100", "flu_rt": "-2.64", "return_code": 0})

    async def run():
        c = KiwoomClient("k", "s", True)
        c._token = "t"
        c._token_exp = datetime.now() + timedelta(hours=1)
        c._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        q = await c.us_quote("QQQ")
        await c.aclose()
        return q

    q = asyncio.run(run())
    assert seen == {"api_id": "usa20100", "path": "/api/us/mrkcond", "body": {"stex_tp": "ND", "stk_cd": "QQQ"}}
    assert q.name == "인베스코 ETF" and q.price == 654.41 and q.change_rate == -2.64


def test_us_balance_matches_rates_when_a_row_has_no_code(monkeypatch):
    async def post(self, path, api_id, body):
        return {"result_list": [{"stk_cd": ""}, {"stk_cd": "KO", "qty": "1"}]}

    async def quote(self, code):
        return Quote(code=code, name=code, price=1, change_rate=1.5)

    monkeypatch.setattr(KiwoomClient, "_post", post)
    monkeypatch.setattr(KiwoomClient, "us_quote", quote)
    assert [(h.code, h.change_rate) for h in asyncio.run(KiwoomClient("k", "s").us_balance())] == [("KO", 1.5)]


def test_exchange_is_found_once_and_remembered(monkeypatch):
    tried = []

    async def post(self, path, api_id, body):
        tried.append(body["stex_tp"])
        if body["stex_tp"] != "NY":
            raise KiwoomError("[1903:종목 정보가 없습니다]")
        return {"stk_nm": "코카콜라", "cur_prc": "96"}

    monkeypatch.setattr(KiwoomClient, "_post", post)

    async def twice():
        c = KiwoomClient("k", "s")
        await c.us_quote("KO")
        await c.us_daily_closes("KO")

    asyncio.run(twice())
    assert tried == ["ND", "NY", "NY"]
