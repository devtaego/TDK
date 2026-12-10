"""예수금(현금) 질문: 키움 kt00001 → 음성 답. 못 불러오면 영웅문 안내."""
import asyncio

from app import chat
from app.clients.kiwoom import KiwoomClient
from tests.fixtures import install


def test_parse_kt00001(monkeypatch):
    k = KiwoomClient("a", "b")

    async def fake_post(path, api_id, body):
        assert path == "/api/dostk/acnt" and api_id == "kt00001" and body == {"qry_tp": "3"}
        return {"entr": "000000012345678", "d2_entra": "000000012000000", "ord_alow_amt": "000000011000000", "return_code": 0}
    monkeypatch.setattr(k, "_post", fake_post)
    assert asyncio.run(k.cash()) == {"cash": 12345678.0, "d2": 12000000.0, "orderable": 11000000.0}

    async def empty_post(path, api_id, body):
        return {"return_code": 0}
    monkeypatch.setattr(k, "_post", empty_post)
    assert asyncio.run(k.cash()) == {}


def test_cash_question(monkeypatch):
    install(monkeypatch)

    async def cash():
        return {"cash": 5_000_000.0, "d2": 5_000_000.0, "orderable": 4_800_000.0}
    monkeypatch.setattr(chat.market, "cash", cash)
    for q in ["예수금 얼마야", "현금 얼마 있어", "주문 가능 금액 알려줘", "잔액 얼마야"]:
        reply, used = asyncio.run(chat.rule_based(q, "normal"))
        assert used == ["get_cash"], q
        assert "예수금은" in reply and "주문 가능 금액은" in reply and "이틀 뒤" not in reply

    async def cash2():
        return {"cash": 5_000_000.0, "d2": 3_000_000.0}
    monkeypatch.setattr(chat.market, "cash", cash2)
    reply, _ = asyncio.run(chat.rule_based("예수금 얼마야", "normal"))
    assert "이틀 뒤" in reply and "주문 가능" not in reply

    async def none():
        return {}
    monkeypatch.setattr(chat.market, "cash", none)
    reply, _ = asyncio.run(chat.rule_based("예수금 얼마야", "normal"))
    assert "영웅문 계좌 화면" in reply


def test_cash_word_not_term_or_flow():
    assert chat.CASH_Q.search("현금흐름 뭐야") is None
    assert chat._term_answer("예수금이 뭐야", "normal").startswith("예수금은 계좌에")
