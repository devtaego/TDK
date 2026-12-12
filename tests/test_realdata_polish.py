"""실데이터로 써 보고 고친 것들: 뉴스 제목 읽기, 손익 부호, 다른 종목 기사 거르기, '브리핑 해줘', 종목 목록 대기."""
import asyncio

from app import chat
from app.briefing import impact_speech
from app.clients.news import relevant
from app.services import market as market_mod
from app.speech import headline, signed_krw
from tests.fixtures import install


def test_headline_reads_cleanly():
    assert headline("D램값 급등의 부메랑…스마트폰·PC 수요 위축") == "D램값 급등의 부메랑, 스마트폰, PC 수요 위축"
    assert headline("반도체·제약 폐유기용제 재활용…연 2만3500톤 처리·...") == "반도체, 제약 폐유기용제 재활용, 연 2만3500톤 처리"
    assert headline("[단독] \"삼성\" 신고가") == "삼성 신고가"


def test_contribution_has_sign():
    assert signed_krw(-2_740_000) == "마이너스 약 274만 원"
    assert "손익 기여 마이너스 약 274만 원" in impact_speech("investor", "SK하이닉스", -1.7, -2_740_000, 0.34)


def test_news_must_name_the_stock():
    assert relevant("SK하이닉스, HBM4 양산", "SK하이닉스")
    assert relevant("하이닉스 신고가", "SK하이닉스")
    assert not relevant("브이엠 9.85% 급락…건식 식각장비주", "SK하이닉스")
    assert relevant("KT&G 배당 확대", "KT&G")


def test_briefing_request_in_chat(monkeypatch):
    install(monkeypatch)
    reply, used = asyncio.run(chat.rule_based("오늘 브리핑 해줘", "normal"))
    assert used == ["get_briefing"]
    assert "잘 못 알아들었어요" not in reply


def test_resolve_code_does_not_wait_for_listing(monkeypatch):
    """종목 목록을 아직 받는 중이어도 보유 종목·별칭은 바로 찾는다 (예전엔 첫 질문이 20초 멈춤)."""
    monkeypatch.setattr(market_mod, "_listed", None)
    monkeypatch.setattr(market_mod.settings, "dart_api_key", "x")
    monkeypatch.setattr(market_mod, "_listed_names", lambda: (_ for _ in ()).throw(AssertionError("목록을 기다림")))
    monkeypatch.setitem(market_mod._held_names, "한미사이언스", "008930")
    assert market_mod.market.resolve_code("삼성전자 왜 내렸어") == "005930"
    assert market_mod.market.resolve_code("한미사이언스 어때") == "008930"


def test_english_duplicate_news_dropped():
    assert relevant("KT&G, 무역의 날 9억불 수출의 탑 수상", "KT&G")
    assert not relevant("KT&G wins $900 mil. export award on overseas cigarette growth", "KT&G")


def test_news_does_not_repeat_name():
    from app.briefing import news_speech
    assert news_speech("investor", "KT&G", "KT&G, 무역의 날 9억불 수출의 탑 수상") == "KT&G 뉴스, 무역의 날 9억불 수출의 탑 수상."


def test_headline_strips_bom_and_empty_commas():
    assert headline("﻿SK하이닉스, D램 생산 접는다") == "SK하이닉스, D램 생산 접는다"
    assert headline('9년 만에 수출 기록 경신…"…"·9억불 수출의 탑 수상') == "9년 만에 수출 기록 경신, 9억불 수출의 탑 수상"


def test_big_amounts_and_number_pairs():
    from app.speech import krw_approx
    assert krw_approx(-177_660_000_000) == "약 1,777억 원"
    assert krw_approx(480_000_000) == "약 4.8억 원"
    assert headline("주력 12·16GB에 집중") == "주력 12와 16GB에 집중"
    assert headline("3·5월 지표") == "3과 5월 지표"
