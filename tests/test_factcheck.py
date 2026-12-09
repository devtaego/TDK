from app import factcheck as fc


def _src(*outs, said=""):
    return fc.Sources.build(list(outs), said)


def test_parse_korean_amounts():
    vals = [s.value for s in fc.spoken_numbers("7만 1천300원, 약 820만 원, 3억 2천만 원, 1.2%, 2,650.12")]
    assert vals == [71300, 8_200_000, 320_000_000, 1.2, 2650.12]


def test_pass_when_numbers_come_from_tools():
    src = _src({"name": "삼성전자", "price": 71300, "change_rate": 1.2})
    assert fc.unverified("삼성전자는 지금 7만 1천300원, 오늘 1.2% 올랐어요.", src) == []


def test_block_made_up_numbers():
    src = _src({"name": "삼성전자", "price": 71300, "change_rate": 1.2})
    assert fc.unverified("삼성전자는 7만 2천 원이고 2.5% 올랐어요.", src) == ["7만 2천 원", "2.5%"]


def test_derived_values_allowed():
    # 평가금액 = 수량 × 현재가, 보유 합계는 칸별 합
    src = _src({"holdings": [{"qty": 50, "price": 71300, "value": 3565000}, {"qty": 10, "price": 212000, "value": 2120000}]})
    assert fc.unverified("삼성전자 50주는 약 357만 원, 전체는 약 569만 원이에요.", src) == []


def test_dates_and_counts_ignored():
    src = _src({})
    assert fc.unverified("12월 11일 오후 3시에 공시 2건이 나왔어요.", src) == []


def test_user_numbers_allowed():
    assert fc.unverified("30주면 그만큼이에요.", _src(said="삼성전자 30주 사면")) == []


def test_tool_outputs_from_history():
    h = [{"role": "user", "content": "q"},
         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "1", "content": '{"price": 1000}'}]}]
    assert fc.tool_outputs_from(h) == [{"price": 1000}]


def test_chat_retries_then_blocks(monkeypatch):
    import asyncio
    from app import chat, budget
    from app.config import settings
    from app.schemas import ChatRequest

    monkeypatch.setattr(type(settings), "llm_enabled", property(lambda s: True))
    monkeypatch.setattr(budget, "take_llm", lambda: True)

    async def rb(text, mode):
        return "못 알아들었어요.", []
    monkeypatch.setattr(chat, "rule_based", rb)
    answers = iter(["삼성전자는 7만 9천 원이에요.", "삼성전자는 7만 1천300원이에요."])

    async def fake_llm(history, mode):
        if not any(isinstance(m["content"], list) for m in history):
            history.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": '{"price": 71300}'}]})
        return next(answers), ["get_quote"], False
    monkeypatch.setattr(chat, "llm_answer", fake_llm)
    r = asyncio.run(chat.handle_chat(ChatRequest(user_id="fc", message="그 반도체 회사 요즘 어떤가")))
    assert "7만 1천300원" in r.reply  # 첫 답의 틀린 숫자는 다시 쓰게 해서 고침

    answers2 = iter(["9만 원이에요.", "8만 원이에요."])

    async def bad_llm(history, mode):
        return next(answers2), ["get_quote"], False
    monkeypatch.setattr(chat, "llm_answer", bad_llm)
    r = asyncio.run(chat.handle_chat(ChatRequest(user_id="fc2", message="그 반도체 회사 요즘 어떤가")))
    assert r.reply.startswith("조회한 값과 숫자가 맞지 않아서")


def test_exact_name_not_fixed_to_preferred(monkeypatch):
    from app import chat
    from app.services import market as m
    from app import stt_fix
    monkeypatch.setattr(m, "_listed", {"삼성전자": "005930", "삼성전자우": "005935"})
    stt_fix._SPAN_IDX["n"] = -1
    text, code = chat.pick_text("삼성전자 왜 올랐어")
    assert code == "005930" and text == "삼성전자 왜 올랐어"


def test_short_or_partial_name_still_fixed(monkeypatch):
    from app import chat
    from app.services import market as m
    from app import stt_fix
    monkeypatch.setattr(m, "_listed", {"서연": "007860", "한미사이언스": "008930", "두산": "000150", "두산에너빌리티": "034020"})
    stt_fix._SPAN_IDX["n"] = -1
    assert chat.pick_text("한미 서연 스 얼마야")[1] == "008930"
    assert chat.pick_text("두산에너빌러티 얼마야")[1] == "034020"
    assert chat.pick_text("두산 얼마야")[1] == "000150"


def test_spaced_name_not_glued_to_preferred(monkeypatch):
    from app import chat
    from app.services import market as m
    from app import stt_fix
    monkeypatch.setattr(m, "_listed", {"삼성전자": "005930", "삼성전자우": "005935"})
    stt_fix._SPAN_IDX["n"] = -1
    assert chat.pick_text("삼성 전자 왜 올랐어")[1] == "005930"
