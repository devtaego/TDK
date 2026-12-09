import asyncio
from datetime import date, timedelta

import httpx
import pytest

from app.clients import fred
from app.clients.fred import parse_latest
from app.config import settings
from app.services.market import market


def _events(monkeypatch, key):
    monkeypatch.setattr(settings, "fred_api_key", key)
    return asyncio.run(market._upcoming_events())


def _mock_fred(monkeypatch, payload):
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)), **kw))


def test_upcoming_merges_fred_and_fomc_in_window(monkeypatch):
    today = date.today()
    payload = {"release_dates": [
        {"release_id": 50, "release_name": "Employment Situation", "date": (today + timedelta(days=2)).isoformat()},
        {"release_id": 10, "release_name": "Consumer Price Index", "date": (today + timedelta(days=5)).isoformat()},
        {"release_id": 999, "release_name": "Other", "date": (today + timedelta(days=1)).isoformat()},
        {"release_id": 50, "release_name": "Employment Situation", "date": (today - timedelta(days=3)).isoformat()},
        {"release_id": 50, "release_name": "Employment Situation", "date": (today + timedelta(days=30)).isoformat()},
    ]}
    _mock_fred(monkeypatch, payload)
    monkeypatch.setattr(fred, "FOMC_DECISIONS", [today + timedelta(days=3), today + timedelta(days=60)])

    events = _events(monkeypatch, "testkey")

    d2 = today + timedelta(days=2)
    d3 = today + timedelta(days=3)
    d5 = today + timedelta(days=5)
    assert [e.title for e in events] == ["미국 고용보고서 발표", "미국 연준 기준금리 결정", "미국 소비자물가 발표"]
    assert [e.stars for e in events] == [None, 3, None]  # 연준 결정은 브리핑에서 빠지지 않게 별 3개
    assert events[0].date == f"{d2.month}월 {d2.day}일"
    assert events[1].date == f"{d3.month}월 {d3.day}일"
    assert events[2].date == f"{d5.month}월 {d5.day}일"


def test_upcoming_without_fred_key_returns_only_fomc(monkeypatch):
    today = date.today()
    monkeypatch.setattr(fred, "FOMC_DECISIONS", [today + timedelta(days=1)])
    events = _events(monkeypatch, "")
    assert [e.title for e in events] == ["미국 연준 기준금리 결정"]


def test_fed_decision_comes_first_on_the_same_day(monkeypatch):
    day = date.today() + timedelta(days=1)
    _mock_fred(monkeypatch, {"release_dates": [{"release_id": 50, "date": day.isoformat()}]})
    monkeypatch.setattr(fred, "FOMC_DECISIONS", [day])
    assert _events(monkeypatch, "k")[0].title == "미국 연준 기준금리 결정"


def test_latest_value_and_change_from_two_observations():
    obs = [{"date": "2026-12-04", "value": "24186.78"}, {"date": "2026-12-03", "value": "24773.02"}]
    q = parse_latest("나스닥 종합", obs)
    assert q.name == "나스닥 종합"
    assert q.value == pytest.approx(24186.78)
    assert q.change_rate == pytest.approx((24186.78 / 24773.02 - 1) * 100)


def test_skips_missing_values():
    obs = [{"date": "2026-12-05", "value": "."}, {"date": "2026-12-04", "value": "100"}, {"date": "2026-12-03", "value": "98"}]
    q = parse_latest("x", obs)
    assert q.value == 100.0 and q.as_of == "2026-12-04"  # 결측일이 아니라 실제 종가 날짜


def test_too_few_observations_raises():
    with pytest.raises(ValueError):
        parse_latest("x", [{"date": "2026-12-04", "value": "100"}])


def test_holdings_are_passed_for_disclosure_schedule(monkeypatch):
    """보유 종목을 넘기면 그 종목 공시 일정까지, 안 넘기면 거시 일정만 (supabase.scheduled_events 의 codes)."""
    from app.clients import supabase
    today = date.today()
    macro = [(today + timedelta(days=2), "금통위")]
    mine = [(today + timedelta(days=1), "키움증권 유상증자 납입일")]

    async def scheduled_rows(start, end, codes=None):
        rows = [{"date": d, "title": t, "type_code": "", "codes": []} for d, t in macro]
        if codes:
            rows += [{"date": d, "title": t, "type_code": "CAPITAL.EQUITY_ISSUE", "codes": ["039490"]} for d, t in mine]
        return rows

    monkeypatch.setattr(settings, "fred_api_key", "")
    monkeypatch.setattr(settings, "supabase_url", "https://x.test")
    monkeypatch.setattr(settings, "supabase_key", "k")
    monkeypatch.setattr(settings, "supabase_demo_user_id", "demo")
    monkeypatch.setattr(supabase, "scheduled_rows", scheduled_rows)
    monkeypatch.setattr(fred, "FOMC_DECISIONS", [])
    evs = asyncio.run(market._upcoming_events(7, ["039490"]))
    assert [(e.title, e.codes) for e in evs] == [("키움증권 유상증자 납입일", ["039490"]), ("금통위", [])]
    assert evs[0].type_code == "CAPITAL.EQUITY_ISSUE"
    assert [e.title for e in asyncio.run(market._upcoming_events(7))] == ["금통위"]
