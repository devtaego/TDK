"""미국 일정: FRED 발표 일정 + 연준 금리 결정 (app/clients/fred.py, backend 와 같은 파일)."""
import asyncio
import os
from datetime import date, timedelta

import httpx

os.environ.setdefault("DB_PATH", "test_air.db")

from app.clients import fred  # noqa: E402
from app.config import settings  # noqa: E402
from app.services.market import market  # noqa: E402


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
        {"release_id": 10, "release_name": "Consumer Price Index", "date": (today + timedelta(days=3)).isoformat()},
    ]}
    _mock_fred(monkeypatch, payload)
    monkeypatch.setattr(settings, "fred_api_key", "testkey")
    monkeypatch.setattr(fred, "FOMC_DECISIONS", [today + timedelta(days=3), today + timedelta(days=60)])

    events = asyncio.run(market._us_schedule())

    d3 = today + timedelta(days=3)
    d5 = today + timedelta(days=5)
    assert [e.title for e in events] == ["미국 고용보고서 발표", "미국 연준 기준금리 결정", "미국 소비자물가 발표",
                                         "미국 소비자물가 발표"]  # 같은 날이면 연준이 먼저
    assert events[0].date == "모레"  # 국내 일정과 같은 말투 (오늘·내일·모레)
    assert events[1].date == f"{d3.month}월 {d3.day}일"
    assert events[3].date == f"{d5.month}월 {d5.day}일"


def test_upcoming_without_fred_key_returns_only_fomc(monkeypatch):
    today = date.today()
    monkeypatch.setattr(settings, "fred_api_key", "")
    monkeypatch.setattr(fred, "FOMC_DECISIONS", [today + timedelta(days=1)])
    events = asyncio.run(market._us_schedule())
    assert [e.title for e in events] == ["미국 연준 기준금리 결정"]
