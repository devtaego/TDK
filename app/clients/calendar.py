"""미국 경제 일정: FRED 릴리스 날짜 API + 연준 FOMC 금리 결정일.

FRED: sort_order=desc로 받으면 미래 날짜가 먼저 오고, include_release_dates_with_no_data=true여야 미래 일정이 포함된다.
FOMC: 연준 공식 일정표(federalreserve.gov/monetarypolicy/fomccalendars.htm)에서 옮김. 2026년 것만 확인됨 (2027년 미확인).
"""
from datetime import date, timedelta

import httpx

from ..schemas import ScheduleEvent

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


# 연준 금리 결정 결과 (결정일, 바뀐 폭 %p, 새 목표 범위 하단·상단). 데이터 API가 없어 발표를 보고 손으로 채운다.
# 2026-10-28 동결 3.75~4.00% (연준 보도자료 monetary20261028a), 2026-12-09 0.25%p 인상 4.00~4.25% (서울신문·VLSI 12/10 보도, 12-0 만장일치)
FOMC_RESULTS = [
    (date(2026, 10, 28), 0.0, 3.75, 4.00),
    (date(2026, 12, 9), 0.25, 4.00, 4.25),
]


def _pct(v: float) -> str:
    return f"{v:g}%"


def last_fomc(today: date | None = None) -> tuple[date, float, float, float] | None:
    """오늘(한국 날짜)까지 나온 가장 최근 연준 결정. 미국 발표는 한국 새벽이라 결정일 당일(미국 날짜)부터 씀."""
    today = today or date.today()
    past = [r for r in FOMC_RESULTS if r[0] <= today]
    return past[-1] if past else None


def us_rate_speech(mode: str = "normal", today: date | None = None) -> str:
    """'미국 금리 얼마야'·'FOMC 결과' 답. 결과가 없으면 빈 문자열."""
    r = last_fomc(today)
    if not r:
        return ""
    d, chg, lo, hi = r
    when = f"{d.month}월 {d.day}일(미국 시간)"
    rng = f"연 {_pct(lo)}에서 {_pct(hi)} 사이"
    if mode == "easy":
        act = "조금 올렸어요" if chg > 0 else "조금 내렸어요" if chg < 0 else "그대로 두었어요"
        return f"미국 중앙은행이 {when}에 기준금리를 {act}. 지금 미국 기준금리는 {rng}예요."
    act = f"{abs(chg):g}%포인트 {'인상' if chg > 0 else '인하'}했어요" if chg else "동결했어요"
    return f"미국 기준금리는 {rng}예요. 연준이 {when} 회의에서 {act}."


def us_rate_brief(today: date | None = None, mode: str = "normal") -> str:
    """아침·취침 전 해외 카드에 붙일 한 줄: 결정 뒤 사흘 안에만."""
    today = today or date.today()
    r = last_fomc(today)
    if not r or (today - r[0]).days > 3:
        return ""
    d, chg, lo, hi = r
    if mode == "easy":
        act = "조금 올려서" if chg > 0 else "조금 내려서" if chg < 0 else "그대로 두어서"
        return f"미국 중앙은행이 기준금리를 {act} 지금 연 {_pct(lo)}에서 {_pct(hi)} 사이예요."
    act = f"{abs(chg):g}%포인트 {'올려' if chg > 0 else '내려'}" if chg else "동결해"
    return f"연준은 {d.month}월 {d.day}일 기준금리를 {act} 연 {_pct(lo)}에서 {_pct(hi)} 사이가 됐어요."


def _spoken(d: date) -> str:
    """국내 일정(event_impact.spoken_date)과 같은 말투: 오늘·내일·모레, 그 뒤는 'N월 N일'."""
    n = (d - date.today()).days
    return {0: "오늘", 1: "내일", 2: "모레"}.get(n, f"{d.month}월 {d.day}일")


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


async def upcoming_events(api_key: str, days: int = 7) -> list[ScheduleEvent]:
    """앞으로 days일 안의 일정. FRED 키가 없으면 FOMC 일정만 돌려준다."""
    today = date.today()
    end = today + timedelta(days=days)
    found = [(d, "미국 연준 기준금리 결정") for d in FOMC_DECISIONS]
    if api_key:
        found += await _fred_dates(api_key)
    found = [(d, t) for d, t in found if today <= d <= end]
    return [ScheduleEvent(date=_spoken(d), title=t) for d, t in sorted(found)]
