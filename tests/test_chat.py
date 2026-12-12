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
    # 실패한 Claude 호출은 기록에 남지 않고, 규칙 답만 문장으로 남음
    assert all(isinstance(m["content"], str) for m in chat._sessions.get("t-fallback", []))


def test_rules_first_llm_only_when_not_understood(monkeypatch):
    calls = []

    async def fake(history, mode):
        calls.append(history[-1]["content"])
        return "이건 Claude 답이에요.", [], False

    install(monkeypatch)
    monkeypatch.setattr(settings, "anthropic_api_key", "fake-key")
    monkeypatch.setattr(chat, "llm_answer", fake)
    res = asyncio.run(chat.handle_chat(ChatRequest(user_id="demo", message="미국 증시 어때", session_id="t-rf")))
    assert "나스닥100" in res.reply and not calls  # 규칙으로 답할 수 있으면 Claude를 부르지 않음
    res = asyncio.run(chat.handle_chat(ChatRequest(user_id="demo", message="요즘 개미들 분위기는 좀 어때", session_id="t-rf")))
    assert res.reply == "이건 Claude 답이에요." and calls


def test_llm_advice_sentence_is_dropped(monkeypatch):
    async def fake(history, mode):
        return "지금 삼성전자를 사세요. 오를 거예요.", [], False

    install(monkeypatch)
    monkeypatch.setattr(settings, "anthropic_api_key", "fake-key")
    monkeypatch.setattr(chat, "llm_answer", fake)
    res = asyncio.run(chat.handle_chat(ChatRequest(user_id="demo", message="고양이 사료 알려줘", session_id="t-unsafe")))
    assert "사세요" not in res.reply and "못 알아들었" in res.reply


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


def test_easy_mode_has_no_advice_or_prediction_words(monkeypatch):
    """쉽게 모드도 사실만: 권유·예측·평가 말이 섞이지 않는다 (자본시장법상 투자권유 오인 방지)."""
    import asyncio
    import re
    from tests.fixtures import install
    install(monkeypatch)
    from app.briefing import build_briefing
    from app.chat import rule_based
    from app import storage
    bad = re.compile(r"사세요|파세요|사 보세요|팔아 보세요|오를 거|내릴 거|떨어질 거|떨어질 수|추천|기회예요|싸요|비싸요|지금 사면|지금 팔면")
    for q in ["삼성전자 얼마야", "내 수익률 어때", "SK하이닉스 왜 올랐어", "종목별 수익률 알려줘", "제일 손해 본 종목 뭐야", "기준금리 얼마야"]:
        r = asyncio.run(rule_based(q, "easy"))[0]
        assert not bad.search(r), (q, r)
    storage.save_settings("easytest", storage.get_settings("easytest").model_copy(update={"mode": "easy"}))
    b = asyncio.run(build_briefing("easytest", mark=False))
    assert b.script and not bad.search(b.script), b.script
    assert "%" not in b.script.split("미국 증시")[0], b.script


def test_rules_from_backend_review():
    import asyncio
    from app.chat import rule_based
    r, _ = asyncio.run(rule_based("하이닉스 전망 어때", "normal"))
    assert r.startswith("사고팔지는 직접 판단")
    r, tools = asyncio.run(rule_based("다우기술 얼마야", "normal"))
    assert "get_overseas_market" not in tools
    _, tools = asyncio.run(rule_based("실업률 어때", "normal"))
    assert tools == ["get_schedule"]
    _, tools = asyncio.run(rule_based("내 종목 뉴스 알려줘", "normal"))
    assert tools == ["get_news"]


def test_demo_questions_from_device_check(monkeypatch):
    """12-08 맥 실측에서 못 알아듣거나 어긋났던 질문."""
    import asyncio
    from app.chat import rule_based
    install(monkeypatch)
    ask = lambda q, m="normal": asyncio.run(rule_based(q, m))[0]
    assert "어제보다" in ask("어제보다 얼마나 벌었어")
    assert ask("PER이 뭐야").startswith("PER은")
    assert ask("공매도가 뭐야", "easy").startswith("공매도는")
    assert "말씀드리지 않아요" in ask("목표가 얼마야")
    assert "오늘 가장 많이 오른" in ask("제일 많이 오른 종목")
    assert "오늘 가장 많이 떨어진" in ask("오늘 제일 많이 내린 거")
    assert "산 가격 대비" in ask("수익률 제일 높은 거")
    assert "불러오지 않아요" in ask("삼성전자 실적 언제야")
    assert "자동매매는 키바가 하지 않아요" in ask("자동매매 해줘")
    assert "잘 못 알아들었" not in ask("관심 종목 알려줘")
    news = ask("내 종목 뉴스 알려줘")
    assert "삼성전자, 삼성전자" not in news and "SK하이닉스, SK하이닉스" not in news


def test_llm_answer_tidied_like_rules():
    from app.chat import tidy_llm
    out = tidy_llm("**코스피**는 5296.48로 1.46% 올랐고 SK하이닉스는 보합이에요.", "easy")
    assert "5,296" in out and "1.5%" in out and "*" not in out and "거의 그대로예요" in out


def test_follow_up_uses_last_stock(monkeypatch):
    import asyncio
    from app import chat
    from app.schemas import ChatRequest
    seen = []

    async def fake_rule(text, mode):
        seen.append(text)
        return "답이에요.", []

    async def no_view(text, used):
        return None
    monkeypatch.setattr(chat, "rule_based", fake_rule)
    monkeypatch.setattr(chat, "build_view", no_view)
    r = asyncio.run(chat._handle_chat(ChatRequest(message="삼성전자 얼마야")))
    asyncio.run(chat._handle_chat(ChatRequest(message="왜 올랐어", session_id=r.session_id)))
    asyncio.run(chat._handle_chat(ChatRequest(message="오늘 시장 어때", session_id=r.session_id)))
    assert seen[1] == "삼성전자 왜 올랐어" and seen[2] == "오늘 시장 어때"


def test_tone_by_mode():
    from app.speech import tone
    assert tone("삼성전자는 0.8% 떨어졌어요. 코스피는 올랐고", "normal") == "삼성전자는 0.8% 하락했어요. 코스피는 상승했고"
    assert tone("0.8% 떨어졌어요", "easy") == "0.8% 떨어졌어요"


def _ask(monkeypatch, q):
    install(monkeypatch)
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    return asyncio.run(chat.handle_chat(ChatRequest(user_id="demo", message=q, session_id="t-" + q))).reply


def test_loss_stock_short_question(monkeypatch):
    assert "NAVER" in _ask(monkeypatch, "손해 종목 있어")


def test_bare_news_means_my_stocks(monkeypatch):
    assert _ask(monkeypatch, "뉴스 알려줘").startswith("내 종목 소식")


def test_stock_news_no_double_name(monkeypatch):
    assert "이에요. 삼성전자," not in _ask(monkeypatch, "삼성전자 뉴스")


def test_week_schedule_copula(monkeypatch):
    assert "발표이에요" not in _ask(monkeypatch, "이번 주 일정")


def test_off_words_end_conversation():
    for w in ["종료", "키바 종료", "꺼", "꺼줘", "키바야 꺼 줘", "ㄲ"]:
        assert _wants_end(w), w
    assert not _wants_end("알림 꺼줘 그리고 삼성전자 얼마야")


def test_next_week_schedule_range(monkeypatch):
    from datetime import date, timedelta
    from app.schemas import ScheduleEvent
    td = date.today()
    nxt = td + timedelta(days=7 - td.weekday() + 2)  # 다음 주 수요일
    far = td + timedelta(days=21)

    async def kr(codes, days=45):
        return [{"date": td, "title": "오늘 발표"}, {"date": nxt, "title": "다음주 발표"}, {"date": far, "title": "먼 발표"},
                {"date": nxt, "title": "테라사이언스 유상증자 납입일"}]

    async def us():
        return [ScheduleEvent(date="오늘", title="미국 CPI 발표")]
    install(monkeypatch)
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(chat.market, "kr_schedule", kr)
    monkeypatch.setattr(chat.market, "schedule", us)
    r = asyncio.run(chat.handle_chat(ChatRequest(user_id="demo", message="다음 주 일정", session_id="t-nw"))).reply
    assert "다음주 발표" in r and "오늘 발표" not in r and "먼 발표" not in r and "유상증자" not in r and "CPI" not in r
