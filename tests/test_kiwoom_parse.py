import asyncio

import httpx

from app.clients.kiwoom import KiwoomClient, _code, _num


def test_num_and_code():
    assert _num("+00071300") == 71300
    assert _num("-3.90") == -3.9
    assert _num("-000.50") == -0.5
    assert _num("") == 0
    assert _code("A005930") == "005930"


def test_balance_parsing_with_fake_server():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/oauth2/token":
            return httpx.Response(200, json={"token": "T", "token_type": "bearer", "expires_dt": "20991231235959", "return_code": 0})
        api_id = req.headers["api-id"]
        assert req.headers["authorization"] == "Bearer T"
        if api_id == "kt00018":
            return httpx.Response(200, json={"return_code": 0, "acnt_evlt_remn_indv_tot": [
                {"stk_cd": "A005930", "stk_nm": "삼성전자", "rmnd_qty": "000000000050",
                 "pur_pric": "000000068000", "cur_prc": "+000000071300"},
            ]})
        if api_id == "ka10001":
            return httpx.Response(200, json={"return_code": 0, "stk_nm": "삼성전자", "cur_prc": "+71300", "flu_rt": "+1.20"})
        return httpx.Response(404)

    c = KiwoomClient("k", "s")
    c._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    hs = asyncio.run(c.balance())
    assert hs[0].code == "005930" and hs[0].qty == 50 and hs[0].price == 71300 and hs[0].change_rate == 1.2
