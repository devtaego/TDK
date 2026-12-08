import asyncio
import json
from datetime import datetime, timedelta

import httpx

from app.clients.kiwoom import KiwoomClient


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
        q = await c.us_quote("QQQ", "ND")
        await c.aclose()
        return q

    q = asyncio.run(run())
    assert seen == {"api_id": "usa20100", "path": "/api/us/mrkcond", "body": {"stex_tp": "ND", "stk_cd": "QQQ"}}
    assert q.name == "인베스코 ETF" and q.value == 654.41 and q.change_rate == -2.64
