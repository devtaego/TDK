"""모의계좌 주문: 모의투자 서버 + ORDER_ENABLED + API_TOKEN일 때만, 실전 서버면 항상 거절."""
import asyncio
import os

os.environ.setdefault("DB_PATH", "test_air.db")

import pytest  # noqa: E402

from app.clients.kiwoom import MOCK, REAL, KiwoomClient, KiwoomError  # noqa: E402

BODY = {"code": "005930", "side": "buy", "qty": 1, "price": 185000}


def test_client_refuses_real_server_and_builds_body(monkeypatch):
    real = KiwoomClient("a", "b", use_mock_server=False)
    assert real.base == REAL
    with pytest.raises(KiwoomError):
        asyncio.run(real.place_order("buy", "005930", 1, 185000))
    mock = KiwoomClient("a", "b", use_mock_server=True)
    assert mock.base == MOCK
    sent = {}

    async def fake_post(path, api_id, body):
        sent.update(path=path, api_id=api_id, body=body)
        return {"ord_no": "0000139", "return_msg": "매수주문이 완료되었습니다"}
    monkeypatch.setattr(mock, "_post", fake_post)
    r = asyncio.run(mock.place_order("sell", "005930", 2, None))
    assert r["ord_no"] == "0000139"
    assert sent["path"] == "/api/dostk/ordr" and sent["api_id"] == "kt10001"
    assert sent["body"]["trde_tp"] == "3" and sent["body"]["ord_uv"] == "" and sent["body"]["ord_qty"] == "2"
    asyncio.run(mock.cancel_order("005930", "0000139"))
    assert sent["api_id"] == "kt10003" and sent["body"]["cncl_qty"] == "0" and sent["body"]["orig_ord_no"] == "0000139"


def test_orderbook_parse(monkeypatch):
    k = KiwoomClient("a", "b")

    async def fake_post(path, api_id, body):
        assert api_id == "ka10004"
        return {"sel_fpr_bid": "+185100", "sel_fpr_req": "120", "sel_2th_pre_bid": "+185200", "sel_2th_pre_req": "90",
                "buy_fpr_bid": "+185000", "buy_fpr_req": "300", "buy_2th_pre_bid": "-184900", "buy_2th_pre_req": "50",
                "bid_req_base_tm": "154500"}
    monkeypatch.setattr(k, "_post", fake_post)
    b = asyncio.run(k.orderbook("005930"))
    assert b["ask"] == [(185100.0, 120.0), (185200.0, 90.0)] and b["bid"][1] == (184900.0, 50.0)
