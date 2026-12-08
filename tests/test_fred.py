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
