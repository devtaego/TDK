"""미국 경제 일정: FRED 릴리스 날짜 API + 연준 FOMC 금리 결정일.

FRED: sort_order=desc로 받으면 미래 날짜가 먼저 오고, include_release_dates_with_no_data=true여야 미래 일정이 포함된다.
FOMC: 연준 공식 일정표(federalreserve.gov/monetarypolicy/fomccalendars.htm)에서 옮김. 2026년 것만 확인됨 (2027년 미확인).
"""
import logging
from datetime import date, timedelta

import httpx

from ..config import settings
from ..schemas import ScheduleEvent

log = logging.getLogger("air.calendar")

URL = "https://api.stlouisfed.org/fred/releases/dates"
# FRED release_id → 음성에 읽을 이름 (50 = Employment Situation, 10 = Consumer Price Index: 실제 응답으로 확인함)
WATCH = {50: "미국 고용보고서 발표", 10: "미국 소비자물가 발표"}
# 연준 금리 결정 발표일 (회의 마지막 날). 2026년은 연준 원문 Statement 날짜.
# 2027년은 원문에 발표일이 없어서 회의 마지막 날로 가정 (잠정 일정: 연준이 전 회의에서 확정)
FOMC_DECISIONS = [
    date(2026, 1, 28), date(2026, 3, 18), date(2026, 4, 29), date(2026, 6, 17),
    date(2026, 7, 29), date(2026, 9, 16), date(2026, 10, 28), date(2026, 12, 9),
    date(2027, 1, 27), date(2027, 3, 17), date(2027, 4, 28), date(2027, 6, 9),
    date(2027, 7, 28), date(2027, 9, 15), date(2027, 10, 27), date(2027, 11, 17),
]


def _spoken(d: date) -> str:
    return f"{d.month}월 {d.day}일"


async def _fred_dates(api_key: str) -> list[tuple[date, str]]:
    params = {
        "api_key": api_key, "file_type": "json", "sort_order": "desc", "limit": 1000,
        "include_release_dates_with_no_data": "true",
    }
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.get(URL, params=params)
        r.raise_for_status()
    out = []
    for item in r.json().get("release_dates", []):
        if item.get("release_id") in WATCH:
            out.append((date.fromisoformat(item["date"]), WATCH[item["release_id"]]))
    return out


def latest_scheduled(rows: list[dict]) -> list[tuple[date, str]]:
    """사건마다 가장 최근 버전만 보고, 아직 '예정'인 것만 남긴다. 발표된 건 제외."""
    latest: dict[str, dict] = {}
    for r in rows:
        cur = latest.get(r["event_id"])
        if cur is None or r["revision_no"] > cur["revision_no"]:
            latest[r["event_id"]] = r
    return [(date.fromisoformat(r["scheduled_date"]), r["title"])
            for r in latest.values() if r["stage"] == "scheduled"]


async def _supabase_macro(start: date, end: date) -> list[tuple[date, str]]:
    """data_analysis 흐름 2가 Supabase air에 넣은 한국 발표 일정 (금통위·CPI·PPI·국제수지 등)."""
    params = [
        ("select", "event_id,revision_no,title,scheduled_date,stage"),
        ("scheduled_date", f"gte.{start}"), ("scheduled_date", f"lte.{end}"),
    ]
    headers = {"apikey": settings.supabase_key, "Authorization": "Bearer " + settings.supabase_key,
               "Accept-Profile": "air"}
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.get(settings.supabase_url.rstrip("/") + "/rest/v1/event_versions", params=params, headers=headers)
        r.raise_for_status()
    # shortcut: 기간 안에서만 최신 버전을 고른다 (날짜가 기간 밖으로 바뀐 사건은 놓친다), 흐름 2 등록 방식이 바뀌면 upgrade
    return latest_scheduled(r.json())


async def upcoming_events(api_key: str, days: int = 7) -> list[ScheduleEvent]:
    """앞으로 days일 안의 일정. FRED 키가 없으면 FOMC 일정만, Supabase 키가 있으면 한국 발표 일정도 합친다."""
    today = date.today()
    end = today + timedelta(days=days)
    found = [(d, "미국 연준 기준금리 결정") for d in FOMC_DECISIONS]
    if api_key:
        found += await _fred_dates(api_key)
    if settings.supabase_enabled:
        try:
            found += await _supabase_macro(today, end)
        except Exception as e:  # 한국 일정이 실패해도 미국 일정은 보여준다
            log.warning("Supabase 발표 일정 조회 실패: %s", e)
    found = [(d, t) for d, t in found if today <= d <= end]
    return [ScheduleEvent(date=_spoken(d), title=t) for d, t in sorted(found)]
