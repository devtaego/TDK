import asyncio

import pytest

from app import chat
from app.schemas import ChatRequest, Holding, IndexQuote, NewsItem
from app.services.market import market
from app.speech import macro_speech, overseas_speech

from . import fixtures


@pytest.fixture(autouse=True)
def fixed_data(monkeypatch):
    fixtures.install(monkeypatch)


def ask(message):
    return asyncio.run(chat.handle_chat(ChatRequest(message=message)))


@pytest.mark.parametrize("call", ["키바야 ", "키바야, ", "키바야", "KIBA ", "키움 에어, "])
def test_call_name_is_not_a_stock(call):
    r = ask(call + "내 수익률 알려줘")
    assert r.tools_used == ["get_portfolio"] and "전체 수익률은" in r.reply


def test_call_name_only_and_real_kiwoom_stock():
    assert ask("키바야!").reply == chat.CALL_REPLY
    assert "키움증권" in ask("키바야 키움 주가 알려줘").reply
    assert chat.CALL_NAME.sub("", "키바는 누구야") == "키바는 누구야"


@pytest.mark.parametrize("rate, expected", [(-1.0, "오늘 오른 종목은 없어요"), (2.0, "가장 많이 오른 종목은")])
def test_best_stock_only_when_something_rose(monkeypatch, rate, expected):
    async def one():
        return [Holding(code="005930", name="삼성전자", qty=1, avg_price=100_000, price=90_000, change_rate=rate)]

    monkeypatch.setattr(market, "holdings", one)
    reply = ask("내 수익률 알려줘").reply
    assert "마이너스 10.0%" in reply and expected in reply


def test_empty_holdings_does_not_crash(monkeypatch):
    async def none():
        return []

    monkeypatch.setattr(market, "holdings", none)
    assert "보유 종목을 확인하지 못했어요" in ask("내 수익률 알려줘").reply


def test_us_stock_news_and_disclosure(monkeypatch):
    async def us_news(code, name):
        return [NewsItem(code=code, source="news", title="엔비디아 신제품 공개")]

    monkeypatch.setattr(market, "news", us_news)
    r = ask("엔비디아 뉴스 알려줘")
    assert r.tools_used == ["get_news"] and "신제품 공개" in r.reply
    assert ask("엔비디아 공시 알려줘").reply == chat.US_DISCLOSURE_REPLY


def test_indices_are_read_with_their_own_dates():
    idx = [IndexQuote(name="S&P500", value=1, change_rate=0.1, as_of="2026-12-03"),
           IndexQuote(name="다우", value=1, change_rate=-0.7, as_of="2026-12-07")]
    s = overseas_speech("easy", idx)
    assert s == "미국 증시는 12월 7일 마감 기준 다우 0.7% 하락, 12월 3일 마감 기준 S&P500 0.1% 상승을 기록했어요."


def test_macro_speech_reads_each_value_with_percent():
    assert macro_speech([("기준금리", 2.5), ("실업률", 3.1)]) == "최근 한국 주요 지표예요. 기준금리 2.5%, 실업률 3.1%."


def test_macro_speech_names_the_period():
    from datetime import date
    s = macro_speech([("기준금리", 2.5, date(2026, 11, 27)), ("실업률", 2.7, date(2026, 10, 31)),
                      ("경제성장률", 1.8, date(2026, 9, 30))])
    assert s == "최근 한국 주요 지표예요. 기준금리 2.5%, 10월 실업률 2.7%, 3분기 경제성장률 1.8%."
