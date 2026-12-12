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


def test_follow_does_not_glue_previous_stock(monkeypatch):
    """'애플 얼마야' 뒤 '예수금 얼마야'·'FOMC 어떻게 됐어'가 '애플 …'로 바뀌어 애플 시세만 나오던 것 (12/11 0시 시연 연습)."""
    from app.schemas import ChatRequest
    install(monkeypatch)

    async def cash():
        return {"cash": 1_000_000.0, "orderable": 900_000.0}
    monkeypatch.setattr(chat.market, "cash", cash)

    async def ask(q):
        return await chat._handle_chat(ChatRequest(user_id="demo", message=q, session_id="follow_cash"))

    async def run():
        await ask("삼성전자 얼마야")
        r1 = await ask("지금 예수금 얼마야")
        r2 = await ask("FOMC 어떻게 됐어")
        r3 = await ask("에프오엠씨 결과 알려줘")
        r4 = await ask("왜 올랐어")
        return r1, r2, r3, r4
    r1, r2, r3, r4 = asyncio.run(run())
    assert r1.tools_used == ["get_cash"] and "예수금은" in r1.reply
    assert not r2.end_conversation and "미국 기준금리" in r2.reply
    assert "미국 기준금리" in r3.reply
    assert "삼성전자" in r4.reply  # 진짜 이어 묻기는 그대로


def test_fomc_when_next_decision(monkeypatch):
    install(monkeypatch)
    reply, _ = asyncio.run(chat.rule_based("FOMC 언제야", "normal"))
    assert "FOMC 금리 결정" in reply and "고용보고서" not in reply
