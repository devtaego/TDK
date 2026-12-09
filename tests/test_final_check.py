"""최종 점검에서 찾은 문제가 다시 생기지 않는지 확인한다."""
import asyncio
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from app import briefing
from app.analysis.impact import portfolio_impacts
from app.clients import dart, kiwoom
from app.main import app
from app.schemas import Holding, Quote, UserSettings
from app.services.market import MarketService, market


def fix_today(monkeypatch, module, day: date):
    class Fixed(date):
        @classmethod
        def today(cls):
            return day

    monkeypatch.setattr(module, "date", Fixed)


# 키움 서버 흉내. reply(토큰, 요청)가 조회 응답을 만든다
def kiwoom_client(monkeypatch, reply):
    issued = []

    def handler(request):
        if request.url.path == "/oauth2/token":
            issued.append(1)
            return httpx.Response(200, json={"token": f"t{len(issued)}", "expires_dt": "20991231235959"})
        return httpx.Response(200, json=reply(request.headers["authorization"]))

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return kiwoom.KiwoomClient("k", "s"), issued


def test_weekly_compares_with_last_week_close_in_the_same_currency(monkeypatch):
    prices = {"005930": 110.0, "TSLA": 90.0}
    asked = []

    async def quote(code):
        return Quote(code=code, name=code, price=prices[code], change_rate=0) if code in prices else None

    async def history(code, before=None):
        asked.append(before)
        return [50.0, 100.0]

    fix_today(monkeypatch, briefing, date(2026, 12, 6))  # 일요일
    monkeypatch.setattr(market, "quote", quote)
    monkeypatch.setattr(market, "history", history)
    hs = [Holding(code=c, name=n, qty=1, avg_price=1, price=p, change_rate=0)
          for c, n, p in (("005930", "삼성전자", 110), ("TSLA", "테슬라", 126_000), ("000660", "SK하이닉스", 100))]  # 미국 잔고는 원화
    c = briefing.Context(UserSettings(), "weekend", "", set(), *portfolio_impacts(hs), [], {})
    item = asyncio.run(briefing.weekly_items(c))[0]
    assert set(asked) == {date(2026, 11, 30)}  # 이번 주 월요일 전날까지
    assert "삼성전자로, 10.0% 올랐어요" in item.speech and "테슬라로, 10.0% 내렸어요" in item.speech
    assert "SK하이닉스는 이번 주 시세를 받지 못해 빼고 계산했어요" in item.speech  # 빠진 종목은 이름으로
    assert item.data["weekly_delta"] == pytest.approx(10 - 14_000)


def test_closes_stop_before_the_given_day(monkeypatch):
    rows = [{"dt": d, "cur_prc": p} for d, p in (("20261201", "3"), ("20261130", "2"), ("20261127", "1"))]
    c, _ = kiwoom_client(monkeypatch, lambda _t: {"return_code": 0, "stk_dt_pole_chart_qry": rows, "result_list": rows})

    async def run():
        return [await f("X", before=date(2026, 11, 30)) for f in (c.daily_closes, c.us_daily_closes)]

    assert asyncio.run(run()) == [[1.0], [1.0]]


@pytest.mark.parametrize("today, begin", [
    (date(2026, 12, 5), "20261204"), (date(2026, 12, 6), "20261204"), (date(2026, 12, 7), "20261204"),  # 토·일·월 → 금
    (date(2026, 12, 8), "20261207"),
])
def test_disclosures_reach_back_over_the_weekend(monkeypatch, today, begin):
    seen = []

    def handler(request):
        seen.append(request.url.params["bgn_de"])
        return httpx.Response(200, json={"status": "013"})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    fix_today(monkeypatch, dart, today)
    asyncio.run(dart.recent_disclosures("k", ["005930"]))
    assert seen == [begin]


BAD_TOKEN = {"return_code": 3, "return_msg": "인증에 실패했습니다[8005:Token이 유효하지 않습니다]"}


def test_invalid_token_is_renewed_once(monkeypatch):
    c, issued = kiwoom_client(monkeypatch, lambda t: BAD_TOKEN if t == "Bearer t1" else {"return_code": 0, "stk_nm": "삼성전자"})

    async def run():
        return await asyncio.gather(*(c.stock_info("005930") for _ in range(3)))

    assert [q.name for q in asyncio.run(run())] == ["삼성전자"] * 3 and len(issued) == 2


def test_token_that_stays_invalid_does_not_loop(monkeypatch):
    c, issued = kiwoom_client(monkeypatch, lambda _t: BAD_TOKEN)
    with pytest.raises(kiwoom.KiwoomError):
        asyncio.run(c.stock_info("005930"))
    assert len(issued) == 2


def test_unknown_code_is_not_a_zero_won_stock(monkeypatch):
    c, _ = kiwoom_client(monkeypatch, lambda _t: {"return_code": 0, "stk_nm": "", "cur_prc": ""})
    with pytest.raises(kiwoom.KiwoomError):
        asyncio.run(c.stock_info("999999"))


def test_too_long_message_is_refused():
    assert TestClient(app).post("/v1/chat", json={"message": "왜" * 501}).status_code == 422


def test_same_lookup_at_once_is_fetched_once():
    calls = []

    async def slow():
        calls.append(1)
        await asyncio.sleep(0.01)
        return 7

    async def run():
        m = MarketService()
        return await asyncio.gather(*(m._cached("k", 60, slow, None) for _ in range(5)))

    assert asyncio.run(run()) == [7] * 5 and len(calls) == 1
