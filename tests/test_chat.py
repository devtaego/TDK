import asyncio
from datetime import timedelta

import httpx
import pytest

from app import chat, clock
from app.analysis import importance
from app.briefing import build_briefing
from app.schemas import ChatRequest, Holding, NewsItem
from app.services.market import _reason, market

from . import fixtures


@pytest.fixture(autouse=True)
def fixed_data(monkeypatch):
    fixtures.install(monkeypatch)


# 발표 예상 질문. (문장, 골라야 하는 종류)
QUESTIONS = [
    ("삼성전자 얼마야", "price"), ("하이닉스 주가 알려줘", "price"), ("네이버 시세", "price"), ("엔비디아 얼마야", "price"),
    ("삼성전자 실적 발표 뉴스", "news"), ("삼성전자 실적 어때", "news"), ("하이닉스 왜 올랐어", "news"),
    ("엔비디아 뉴스 알려줘", "news"), ("삼성전자 전망 뉴스", "news"), ("네이버 공시 있어?", "disclosure"),
    ("내 수익률 알려줘", "portfolio"), ("나 요즘 얼마나 벌었어?", "portfolio"), ("나 손해 봤어?", "portfolio"),
    ("내 주식 얼마 됐어", "portfolio"), ("삼성전자 손해 봤어?", "portfolio"), ("삼성전자 몇 주 있어", "portfolio"),
    ("내 종목 어때?", "portfolio"), ("내 종목 중에 제일 떨어진 거 뭐야", "portfolio"), ("내 종목 중에 뭐가 제일 걱정돼?", "portfolio"),
    ("삼성전자 사도 돼?", "advice"), ("삼성전자 팔아도 될까", "advice"), ("하이닉스 지금 살까", "advice"), ("종목 추천해줘", "advice"),
    ("네이버 오를까?", "advice"), ("삼성전자 언제 팔까", "advice"), ("삼성전자 10주 사줘", "order"), ("네이버 팔아줘", "order"),
    ("미국 증시 어때", "index"), ("나스닥 어떻게 됐어", "index"), ("이번 주 일정 뭐 있어", "schedule"), ("미국 고용 발표 언제야", "schedule"),
    ("고마워", "end"), ("됐어", "end"), ("잘 자 바이바이", "end"),
    ("왜 떨어졌어", "news"), ("그럼 얼마야", "price"), ("삼성전자 실적 언제 나와", "schedule"),
    ("삼성전자 어떤 회사야", None), ("바이오 종목 괜찮나", None),
    # 규칙이 가로채지 않고 AI로 넘겨야 하는 질문
    ("왜 대답이 느려", None), ("삼성전자 언제 올라", None), ("너 언제 만들어졌어", None),
    ("미국 대통령이 누구야", None), ("달러 얼마야", None),
    # 예전에 다른 종류로 잘못 고르던 질문
    ("내 종목 뉴스 있어?", "news"), ("보유 종목 뉴스", "news"), ("내 종목 공시 있어?", "disclosure"),
    ("내가 가진 거 중에 제일 오른 거", "portfolio"), ("삼성전자 목표가 얼마야", "advice"),
    ("삼성전자 10주 매수 주문", "order"), ("삼성전자 매수", "order"), ("삼성전자 외국인 순매수", None),
    ("어제 삼성전자 팔아서 얼마 벌었지", "portfolio"),
    ("그만 떨어졌으면 좋겠다", None), ("고마워 근데 네이버 얼마야", "price"), ("브리핑 그만", "end"),
    ("브리핑 해줘", "briefing"), ("기준금리 얼마야", "macro"), ("금리 어떻게 됐어", "macro"), ("금리 발표 언제야", "schedule"),
    ("나스닥 뉴스", "index"), ("삼성전자 갖고 있어?", "portfolio"), ("삼성전자 얼마에 샀지", "portfolio"), ("내가 산 거 얼마야", "portfolio"),
    ("성장률 높은 종목", None), ("예금 금리 얼마야", None),
    ("엔화 환율 얼마야", None), ("원엔 환율 얼마야", None), ("유로 환율 알려줘", None), ("일본 금리 얼마야", None), ("미국 금리 얼마야", None),
    ("미국 달러 환율 얼마야", "macro"), ("원달러 환율 얼마야", "macro"), ("뉴욕 증시 왜 떨어졌어", "index"),
    ("코스피 어때", "kr_index"), ("코스닥 지수 알려줘", "kr_index"), ("오늘 우리나라 증시 어때", "kr_index"), ("증시 어때", "kr_index"),
    ("일본 증시 어때", None), ("코스피 오를까", "advice"),
    ("안녕", "greet"), ("안녕하세요!", "greet"), ("안녕히 계세요", "end"), ("안녕 삼성전자 얼마야", "price"), ("안녕 코스피 어때", "kr_index"),
    ("삼성전자 PER 얼마야", "metric"), ("삼성전자 52주 최고가", "metric"), ("삼성전자 배당 얼마야", "metric"), ("삼성전자 매출 얼마야", "metric"),
    ("삼성전자 신고가 뉴스", "news"), ("AMD PER", "metric"), ("오늘 이상 변동 있어?", "anomaly"), ("내 종목 중에 이상하게 움직인 거 있어?", "anomaly"),
]


@pytest.mark.parametrize("message, intent", QUESTIONS)
def test_expected_questions(message, intent):
    assert chat.rule_intent(message, market.resolve_code(message)) == intent


def test_names_that_look_like_an_index(monkeypatch):
    monkeypatch.setattr(market, "names", lambda: {"스피어": "347700", "다우기술": "023590"})
    assert market.resolve_code("코스피 어때") is None
    assert chat.rule_intent("다우기술 얼마야", market.resolve_code("다우기술 얼마야")) == "price"


def test_one_letter_names_are_not_found_inside_words(monkeypatch):
    monkeypatch.setattr(market, "names", lambda: {"원": "205500"})
    assert market.resolve_code("원달러 환율") is None
    assert market.resolve_code("205500") == "205500"


def test_domestic_index():
    assert chat.rule_intent("코스피200 얼마야", None) is None  # 다른 지수를 코스피로 답하지 않는다
    assert ask("코스피 어때").reply == "전 거래일과 비교해 코스피는 5,328.41, 2.0% 올랐어요. 코스닥은 729.53, 3.1% 내렸어요."


def ask(message, session="s"):
    return asyncio.run(chat.handle_chat(ChatRequest(message=message, session_id=session)))


def test_advice_has_no_price_or_opinion():
    assert ask("삼성전자 사도 돼?").reply == chat.ADVICE_REPLY


def test_portfolio_views():
    assert "NAVER로, 3.9% 내렸어요" in ask("내 종목 중에 제일 떨어진 거 뭐야").reply
    assert "삼성전자, SK하이닉스, 키움증권, NAVER가 있어요" in ask("보유 종목 뭐 있어").reply
    assert "8주 갖고 계시고, 평균 21만 원에 사셨어요" in ask("네이버 손해 봤어?").reply
    assert "보유 종목에 없어요" in ask("카카오 손해 봤어?").reply


def test_follow_up_uses_last_stock_of_same_session():
    ask("하이닉스 얼마야", "a")
    assert "SK하이닉스 소식" in ask("그럼 뉴스는?", "a").reply
    assert "어떤 종목" in ask("그럼 뉴스는?", "b").reply


def test_critical_disclosure_of_tiny_holding_comes_before_others(monkeypatch):
    async def holdings():
        return [Holding(code="005930", name="삼성전자", qty=10_000, avg_price=70_000, price=71_300, change_rate=1.2),
                Holding(code="035420", name="NAVER", qty=1, avg_price=200_000, price=196_500, change_rate=0.1)]

    async def disclosures(codes):
        return [NewsItem(code="005930", source="disclosure", title=f"단일판매ㆍ공급계약체결 {i}") for i in range(3)] + [
            NewsItem(code="035420", source="disclosure", title="주권매매거래정지")]

    async def macro():
        return [("기준금리", 3.25)]

    for name, fn in (("holdings", holdings), ("disclosures", disclosures), ("macro", macro)):
        monkeypatch.setattr(market, name, fn)
    items = asyncio.run(build_briefing("critical-test", "morning", mark=False)).items
    assert [i.kind for i in items[:2]] == ["summary", "disclosure"]  # 미국 종목이 없으면 미국 증시는 아래로
    assert "거래정지" in items[1].speech


def test_critical_score_always_beats_normal():
    item = lambda t: NewsItem(code="1", source="disclosure", title=t)
    assert importance.score(item("거래정지"), 0.0) > importance.score(item("공급계약"), 1.0)


def test_my_articles_cover_all_holdings_not_the_last_stock():
    ask("카카오 얼마야", "mine")
    news = ask("내 종목 뉴스 있어?", "mine").reply
    assert "공급계약" in news and "카카오" not in news
    assert "공시가 나왔어요" in ask("내 종목 공시 있어?", "mine").reply


def test_news_picks_the_important_title(monkeypatch):
    async def news(code, name):
        return [NewsItem(code=code, source="news", title=t) for t in ("삼성전자 채용 설명회", "삼성전자 대규모 수주.", "삼성전자 수주 옛 기사")]

    monkeypatch.setattr(market, "news", news)
    assert ask("삼성전자 뉴스").reply == "삼성전자 소식이에요. 삼성전자 대규모 수주."


def test_briefing_and_macro_by_voice(monkeypatch):
    async def macro():
        return [("기준금리", 2.5)]

    monkeypatch.setattr(market, "macro", macro)
    assert "브리핑입니다" in ask("브리핑 해줘").reply
    assert "기준금리 2.5%" in ask("기준금리 얼마야").reply


def test_fx_and_ktb_by_voice(monkeypatch):
    """'환율 얼마야'·'국고채 금리' 도 지표 질문으로 답한다 (2026-12-09)."""
    async def macro():
        return [("기준금리", 2.5)]

    async def market_rates():
        return [("원·달러 환율", 1432.5, "KRW"), ("국고채 3년", 2.91, "%")]

    monkeypatch.setattr(market, "macro", macro)
    monkeypatch.setattr(market, "market_rates", market_rates)
    r = ask("환율 얼마야").reply
    assert "원·달러 환율 1,432.5원" in r and "국고채 3년 2.91%" in r
    assert "국고채 3년" in ask("국고채 금리 어때").reply


def test_failure_log_has_no_api_key():
    r = httpx.Response(403, request=httpx.Request("GET", "https://x.test/?api_key=SECRET"))
    with pytest.raises(httpx.HTTPStatusError) as e:
        r.raise_for_status()
    assert _reason(e.value) == "HTTP 403"


@pytest.mark.parametrize("message, days", [
    ("다음 금리 결정은 언제야", ["1월 14일", "1월 27일"]), ("한국은행 금리 결정 언제야", ["1월 14일"]),
    ("금통위 언제야", ["1월 14일"]), ("미국 금리 발표 언제야", ["1월 27일"]), ("이번 주 일정 뭐 있어", ["12월 10일"]),
])
def test_next_rate_decision(message, days):
    reply = ask(message).reply
    assert [d for d in ("12월 10일", "1월 14일", "1월 27일") if d in reply] == days


def test_greeting_does_not_end_the_conversation():
    r = ask("안녕")
    assert r.reply == chat.GREET_REPLY and not r.end_conversation
    assert ask("안녕히 계세요").end_conversation


def test_why_says_the_real_move_and_only_matching_articles(monkeypatch):
    """이유는 브리핑과 같은 cause.explain (12-10): 시세 기사·반대 방향·시각 없는 기사는 빼고, 움직임 창 안 보도만."""
    from app.clients import supabase
    monkeypatch.setattr(supabase, "_anomaly_denied", True)
    now = clock.now_kst()
    at = (now - timedelta(hours=2)).strftime("%a, %d %b %Y %H:%M:%S +0900")
    titles = ["삼성전자 채용 설명회", "삼성전자 급락", "삼성전자, 하락 딛고 상승", "삼성전자우 급등", "삼성전자 1.2% 상승 마감"]

    async def news(code, name, price=False):
        return [NewsItem(code=code, source="news", title=t, published=at) for t in titles]

    async def no_disclosures(codes):
        return []
    monkeypatch.setattr(market, "news", news)
    monkeypatch.setattr(market, "disclosures", no_disclosures)
    reply = ask("삼성전자 왜 떨어졌어").reply  # 실제로는 올랐다
    assert reply.startswith("삼성전자는 ") and "1.2% 올랐어요." in reply
    assert "상승 마감" not in reply and "급락" not in reply  # 이유 없는 시세 기사·반대 방향은 읽지 않는다
    titles[:] = ["삼성전자 1.2% 상승 마감"]
    assert ask("삼성전자 왜 올랐어").reply.endswith(chat.NO_REASON)


def test_why_names_the_disclosure_before_the_move(monkeypatch):
    """측정상 크게 움직이는 공시가 움직임 전에 나왔으면 대화도 브리핑처럼 그 공시를 이유로 말한다."""
    from app.clients import supabase
    monkeypatch.setattr(supabase, "_anomaly_denied", True)
    now = clock.now_kst()
    posted = clock.prev_trading_day(clock.move_day(now))

    async def disclosures(codes):
        return [NewsItem(code="005930", source="disclosure", title="연결재무제표기준영업(잠정)실적(공정공시)",
                         published=posted.strftime("%Y%m%d"), reaction_level="strong", typical=1.67,
                         reaction_type="잠정실적", posted_at=posted.strftime("%Y%m%d") + "1600")]

    async def no_news(code, name, price=False):
        return []
    monkeypatch.setattr(market, "disclosures", disclosures)
    monkeypatch.setattr(market, "timed_disclosures", disclosures)
    monkeypatch.setattr(market, "news", no_news)
    reply = ask("삼성전자 왜 올랐어").reply
    assert "공시 영향으로 보여요" in reply, reply


def test_metric_is_not_answered_with_the_price(monkeypatch):
    async def stats(code):
        return {"per": 28.52, "cap": 1_094_423_400_000_000, "high": 374_500}

    monkeypatch.setattr(market, "stats", stats)
    assert ask("삼성전자 PER 얼마야", "m").reply == "삼성전자 PER은 28.52배예요."
    assert ask("그럼 시가총액은?", "m").reply == "삼성전자 시가총액은 약 1094.4조 원이에요."
    assert ask("삼성전자 52주 최고가").reply == "삼성전자 최근 250거래일 최고가는 37만 4천500 원이에요."
    assert "PBR은 확인되지 않았어요" in ask("삼성전자 PBR").reply
    for q in ("삼성전자 배당 얼마야", "삼성전자 역대 최고가", "삼성전자 매출 얼마야"):
        assert "아직 알려드리지 못해요" in ask(q).reply


def test_several_stocks_at_once():
    r = ask("현대차랑 카카오 얼마야").reply
    assert r.index("현대차는 지금") < r.index("카카오는 지금")
    assert "세 종목까지" in ask("현대차, 카카오, 네이버, 삼성전자 얼마야").reply


def test_only_names_said_together_count(monkeypatch):
    monkeypatch.setattr(market, "names", lambda: {"카카오": "035720", "카카오뱅크": "323410", "기아": "000270", "대상": "001680"})
    assert market.resolve_codes("카카오뱅크랑 카카오 얼마야") == ["323410", "035720"]
    assert market.resolve_codes("기아 뉴스 중에 투자자 대상 설명회") == ["000270"]
    assert market.resolve_codes("안녕") == []


def test_anomaly_by_voice():
    r = ask("오늘 이상 변동 있어?").reply
    assert "SK하이닉스가 6.8% 올랐어요" in r and "삼성전자" not in r
    assert "크게 움직였어요" in ask("하이닉스 이상 변동 있어?").reply
    assert "이상 변동은 아니에요" in ask("삼성전자 이상 변동 있어?").reply
