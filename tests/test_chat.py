import asyncio

from app import chat
from app.config import settings
from app.schemas import ChatRequest
from app.chat import _wants_end, _trim, MAX_TURNS
from tests.fixtures import install


def test_bio_is_not_end_word():
    assert not _wants_end("바이오 종목 뉴스 알려줘")


def test_goodbye_ends_conversation():
    assert _wants_end("잘 자 바이바이")
    assert _wants_end("고마워")


def test_trim_keeps_last_user_turns_only():
    history = []
    for i in range(MAX_TURNS + 3):
        history.append({"role": "user", "content": f"q{i}"})
        history.append({"role": "assistant", "content": [{"type": "text", "text": f"a{i}"}]})
    trimmed = _trim(history)
    user_texts = [m["content"] for m in trimmed if m["role"] == "user"]
    assert len(user_texts) == MAX_TURNS
    assert user_texts[0] == "q3"  # 가장 오래된 3턴이 잘려 나감
    assert trimmed[0]["role"] == "user"  # 도구 결과 중간에서 자르지 않음


def test_llm_failure_falls_back_to_rules(monkeypatch):
    async def boom(history, mode):
        raise RuntimeError("LLM down")

    install(monkeypatch)  # 미국 지수 등 고정 데이터 (이게 없으면 다른 테스트 순서에 따라 결과가 달라짐)
    monkeypatch.setattr(settings, "anthropic_api_key", "fake-key")
    monkeypatch.setattr(chat, "llm_answer", boom)
    res = asyncio.run(chat.handle_chat(ChatRequest(user_id="demo", message="미국 증시 어때", session_id="t-fallback")))
    assert "나스닥100" in res.reply  # 규칙 기반 답변으로 대체됨
    assert res.tools_used == ["get_overseas_market"]
    assert "t-fallback" not in chat._sessions or not chat._sessions["t-fallback"]


def test_easy_and_detailed_modes_sound_different(monkeypatch):
    import asyncio
    from tests.fixtures import install
    install(monkeypatch)
    from app.chat import rule_based
    run = lambda q, m: asyncio.run(rule_based(q, m))[0]
    for q in ["삼성전자 얼마야", "내 수익률 어때", "종목별 수익률 알려줘", "기준금리 얼마야"]:
        e, d = run(q, "easy"), run(q, "investor")
        assert e != d, q
    assert "평균 단가" in run("삼성전자 얼마야", "investor") and "처음 샀을 때보다" in run("삼성전자 얼마야", "easy")
    assert "%" not in run("종목별 수익률 알려줘", "easy")
